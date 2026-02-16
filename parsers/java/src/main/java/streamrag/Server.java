package streamrag;

import org.msgpack.core.MessagePack;
import org.msgpack.core.MessagePacker;
import org.msgpack.core.MessageUnpacker;
import org.msgpack.value.Value;
import org.msgpack.value.MapValue;

import java.io.*;
import java.net.StandardProtocolFamily;
import java.net.UnixDomainSocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.ServerSocketChannel;
import java.nio.channels.SocketChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

/**
 * StreamRAG native Java parser daemon.
 *
 * Listens on a Unix domain socket, reads length-prefixed msgpack frames,
 * and dispatches parse requests for .java files.
 */
public class Server {

    private static Path socketPath;
    private static Path pidPath;
    private static volatile boolean running = true;
    private static ServerSocketChannel serverChannel;

    public static void main(String[] args) throws Exception {
        socketPath = parseSocketArg(args);
        pidPath = Path.of(socketPath.toString().replace(".sock", ".pid"));

        // Clean up stale socket
        Files.deleteIfExists(socketPath);

        var address = UnixDomainSocketAddress.of(socketPath);

        try (var server = ServerSocketChannel.open(StandardProtocolFamily.UNIX)) {
            serverChannel = server;
            server.bind(address);
            writePidFile();

            System.err.println("Java parser daemon listening on " + socketPath
                    + " (pid: " + ProcessHandle.current().pid() + ")");

            // Signal handlers for clean shutdown
            Runtime.getRuntime().addShutdownHook(new Thread(Server::cleanup));

            while (running) {
                try {
                    SocketChannel client = server.accept();
                    // Handle each connection in a new thread
                    new Thread(() -> handleConnection(client)).start();
                } catch (Exception e) {
                    if (running) {
                        System.err.println("Accept error: " + e.getMessage());
                    }
                }
            }
        } finally {
            cleanup();
        }
    }

    private static Path parseSocketArg(String[] args) {
        for (int i = 0; i < args.length - 1; i++) {
            if ("--socket".equals(args[i])) {
                return Path.of(args[i + 1]);
            }
        }
        System.err.println("Usage: java -jar parser.jar --socket <path>");
        System.exit(1);
        return null;
    }

    private static void writePidFile() {
        try {
            Files.writeString(pidPath, String.valueOf(ProcessHandle.current().pid()));
        } catch (IOException e) {
            System.err.println("Warning: failed to write PID file: " + e.getMessage());
        }
    }

    private static void cleanup() {
        try { Files.deleteIfExists(socketPath); } catch (Exception ignored) {}
        try { Files.deleteIfExists(pidPath); } catch (Exception ignored) {}
    }

    private static void handleConnection(SocketChannel channel) {
        try {
            ByteBuffer headerBuf = ByteBuffer.allocate(4);
            while (running) {
                // Read 4-byte length header
                headerBuf.clear();
                int read = readFully(channel, headerBuf);
                if (read < 4) break; // Connection closed

                headerBuf.flip();
                int payloadLen = headerBuf.getInt();
                if (payloadLen <= 0 || payloadLen > 64 * 1024 * 1024) {
                    break; // Invalid frame
                }

                // Read payload
                ByteBuffer payloadBuf = ByteBuffer.allocate(payloadLen);
                read = readFully(channel, payloadBuf);
                if (read < payloadLen) break;

                payloadBuf.flip();
                byte[] payloadBytes = new byte[payloadLen];
                payloadBuf.get(payloadBytes);

                // Decode msgpack request
                byte[] responseBytes;
                boolean shouldShutdown = false;
                try (MessageUnpacker unpacker = MessagePack.newDefaultUnpacker(payloadBytes)) {
                    Value val = unpacker.unpackValue();
                    var result = handleRequest(val);
                    responseBytes = result.response;
                    shouldShutdown = result.shutdown;
                } catch (Exception e) {
                    responseBytes = encodeError("Failed to decode request: " + e.getMessage());
                }

                // Write length-prefixed response
                ByteBuffer respHeader = ByteBuffer.allocate(4);
                respHeader.putInt(responseBytes.length);
                respHeader.flip();
                channel.write(respHeader);
                channel.write(ByteBuffer.wrap(responseBytes));

                if (shouldShutdown) {
                    running = false;
                    if (serverChannel != null) {
                        try { serverChannel.close(); } catch (Exception ignored) {}
                    }
                    break;
                }
            }
        } catch (Exception e) {
            System.err.println("Connection error: " + e.getMessage());
        } finally {
            try { channel.close(); } catch (Exception ignored) {}
        }
    }

    private static int readFully(SocketChannel channel, ByteBuffer buf) throws IOException {
        int total = 0;
        while (buf.hasRemaining()) {
            int n = channel.read(buf);
            if (n < 0) return total;
            total += n;
        }
        return total;
    }

    static record RequestResult(byte[] response, boolean shutdown) {}

    static RequestResult handleRequest(Value val) throws IOException {
        if (!val.isMapValue()) {
            return new RequestResult(encodeError("Request must be a msgpack map"), false);
        }

        MapValue map = val.asMapValue();
        String action = getStr(map, "action");
        if (action == null) action = "";

        return switch (action) {
            case "ping" -> new RequestResult(encodeOk(), false);
            case "shutdown" -> new RequestResult(encodeOk(), true);
            case "parse" -> {
                String filePath = getStr(map, "file_path");
                if (filePath == null) filePath = "unnamed.java";
                String source = getStringOrBin(map, "source");
                if (source == null) {
                    yield new RequestResult(
                            encodeError("Missing 'source' field in parse request"), false);
                }
                try {
                    List<Map<String, Object>> entities = Parser.parse(source, filePath);
                    yield new RequestResult(encodeEntities(entities), false);
                } catch (Exception e) {
                    yield new RequestResult(encodeError(e.getMessage()), false);
                }
            }
            default -> new RequestResult(
                    encodeError("Unknown action: " + action), false);
        };
    }

    private static String getStr(MapValue map, String key) {
        for (var entry : map.entrySet()) {
            Value kv = entry.getKey();
            String k;
            if (kv.isStringValue()) k = kv.asStringValue().asString();
            else if (kv.isBinaryValue()) k = new String(kv.asBinaryValue().asByteArray());
            else continue;
            if (key.equals(k)) {
                Value v = entry.getValue();
                if (v.isStringValue()) return v.asStringValue().asString();
                if (v.isBinaryValue()) return new String(v.asBinaryValue().asByteArray());
            }
        }
        return null;
    }

    private static String getStringOrBin(MapValue map, String key) {
        for (var entry : map.entrySet()) {
            String k;
            Value kv = entry.getKey();
            if (kv.isStringValue()) k = kv.asStringValue().asString();
            else if (kv.isBinaryValue()) k = new String(kv.asBinaryValue().asByteArray());
            else continue;

            if (key.equals(k)) {
                Value v = entry.getValue();
                if (v.isStringValue()) return v.asStringValue().asString();
                if (v.isBinaryValue()) return new String(v.asBinaryValue().asByteArray());
            }
        }
        return null;
    }

    private static byte[] encodeOk() throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (MessagePacker packer = MessagePack.newDefaultPacker(out)) {
            packer.packMapHeader(1);
            packer.packString("ok");
            packer.packBoolean(true);
        }
        return out.toByteArray();
    }

    private static byte[] encodeError(String message) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (MessagePacker packer = MessagePack.newDefaultPacker(out)) {
            packer.packMapHeader(3);
            packer.packString("ok");
            packer.packBoolean(false);
            packer.packString("error");
            packer.packString(message);
            packer.packString("entities");
            packer.packArrayHeader(0);
        }
        return out.toByteArray();
    }

    private static byte[] encodeEntities(List<Map<String, Object>> entities) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (MessagePacker packer = MessagePack.newDefaultPacker(out)) {
            packer.packMapHeader(2);
            packer.packString("ok");
            packer.packBoolean(true);
            packer.packString("entities");
            packer.packArrayHeader(entities.size());
            for (Map<String, Object> entity : entities) {
                packEntity(packer, entity);
            }
        }
        return out.toByteArray();
    }

    @SuppressWarnings("unchecked")
    private static void packEntity(MessagePacker packer, Map<String, Object> entity) throws IOException {
        packer.packMapHeader(entity.size());
        for (var entry : entity.entrySet()) {
            packer.packString(entry.getKey());
            packValue(packer, entry.getValue());
        }
    }

    private static void packValue(MessagePacker packer, Object val) throws IOException {
        if (val == null) {
            packer.packNil();
        } else if (val instanceof String s) {
            packer.packString(s);
        } else if (val instanceof Integer i) {
            packer.packInt(i);
        } else if (val instanceof Long l) {
            packer.packLong(l);
        } else if (val instanceof Double d) {
            packer.packDouble(d);
        } else if (val instanceof Boolean b) {
            packer.packBoolean(b);
        } else if (val instanceof List<?> list) {
            packer.packArrayHeader(list.size());
            for (Object item : list) {
                packValue(packer, item);
            }
        } else {
            System.err.println("Warning: unknown type in packValue: " + val.getClass().getName());
            packer.packNil();
        }
    }
}
