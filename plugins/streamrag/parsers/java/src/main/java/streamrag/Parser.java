package streamrag;

import com.github.javaparser.JavaParser;
import com.github.javaparser.ParseResult;
import com.github.javaparser.ParserConfiguration;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.ImportDeclaration;
import com.github.javaparser.ast.body.*;
import com.github.javaparser.ast.expr.*;
import com.github.javaparser.ast.nodeTypes.NodeWithAnnotations;
import com.github.javaparser.ast.nodeTypes.NodeWithExtends;
import com.github.javaparser.ast.nodeTypes.NodeWithImplements;
import com.github.javaparser.ast.type.ClassOrInterfaceType;
import com.github.javaparser.ast.visitor.VoidVisitorAdapter;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Pattern;

/**
 * Extracts code entities from Java source using JavaParser.
 */
public class Parser {

    // ── Builtin filters ──────────────────────────────────────────────────

    private static final Set<String> BUILTINS = Set.of(
            // Core classes
            "System", "String", "Integer", "Long", "Double", "Float",
            "Boolean", "Character", "Byte", "Short",
            "Object", "Class", "Enum",
            "Math", "StrictMath",
            "Thread", "Runnable",
            // Collections
            "Collections", "Arrays",
            "List", "ArrayList", "LinkedList",
            "Map", "HashMap", "TreeMap", "LinkedHashMap", "ConcurrentHashMap",
            "Set", "HashSet", "TreeSet", "LinkedHashSet",
            "Queue", "Deque", "ArrayDeque", "PriorityQueue",
            "Stack", "Vector",
            // Modern Java
            "Optional", "Stream", "Collectors",
            "CompletableFuture", "Future",
            "Consumer", "Supplier", "Function", "Predicate", "BiFunction",
            // I/O
            "File", "Path", "Paths", "Files",
            "InputStream", "OutputStream", "Reader", "Writer",
            "BufferedReader", "BufferedWriter", "PrintWriter",
            "Scanner",
            // Exceptions
            "Exception", "RuntimeException", "Error",
            "NullPointerException", "IllegalArgumentException",
            "IllegalStateException", "UnsupportedOperationException",
            "IndexOutOfBoundsException", "ClassNotFoundException",
            "IOException", "FileNotFoundException",
            // Annotations
            "Override", "Deprecated", "SuppressWarnings", "FunctionalInterface",
            // Keywords / values
            "this", "super", "null", "true", "false",
            "void", "int", "long", "double", "float", "boolean", "char", "byte", "short",
            "var"
    );

    private static final Set<String> COMMON_METHODS = Set.of(
            // Object methods
            "toString", "equals", "hashCode", "getClass", "clone", "finalize",
            "wait", "notify", "notifyAll", "compareTo",
            // Collection methods
            "add", "remove", "get", "set", "put", "contains", "containsKey",
            "containsValue", "size", "isEmpty", "clear", "iterator",
            "toArray", "addAll", "removeAll", "retainAll",
            "keySet", "values", "entrySet",
            // Stream methods
            "stream", "parallelStream", "of", "map", "filter", "reduce",
            "collect", "forEach", "flatMap", "sorted", "distinct",
            "limit", "skip", "count", "findFirst", "findAny",
            "anyMatch", "allMatch", "noneMatch",
            "toList", "toSet", "toMap", "joining", "groupingBy",
            // String methods
            "length", "charAt", "substring", "indexOf", "lastIndexOf",
            "trim", "strip", "split", "replace", "replaceAll",
            "startsWith", "endsWith", "matches",
            "toLowerCase", "toUpperCase", "format", "valueOf",
            // Optional methods
            "isPresent", "orElse", "orElseGet", "orElseThrow",
            "ifPresent", "ifPresentOrElse",
            // I/O methods
            "read", "write", "close", "flush", "print", "println",
            "readLine", "append", "delete",
            // Builder / getter / setter
            "build", "builder",
            // Logging
            "info", "debug", "warn", "error", "trace",
            // Misc
            "run", "start", "stop", "execute", "call",
            "getName", "setName", "getType", "getId"
    );

    // ── Public API ───────────────────────────────────────────────────────

    /**
     * Parse Java source code and extract entities.
     */
    public static List<Map<String, Object>> parse(String source, String filePath) {
        if (source == null || source.isBlank()) {
            return List.of();
        }

        ParserConfiguration config = new ParserConfiguration()
                .setLanguageLevel(ParserConfiguration.LanguageLevel.JAVA_17);
        JavaParser parser = new JavaParser(config);
        ParseResult<CompilationUnit> result = parser.parse(source);

        if (!result.isSuccessful() || result.getResult().isEmpty()) {
            throw new RuntimeException("Parse error: " +
                    result.getProblems().stream()
                            .map(p -> p.getMessage())
                            .reduce((a, b) -> a + "; " + b)
                            .orElse("unknown"));
        }

        CompilationUnit cu = result.getResult().get();
        List<Map<String, Object>> entities = new ArrayList<>();
        String[] sourceLines = source.split("\n", -1);

        // Extract imports
        for (ImportDeclaration imp : cu.getImports()) {
            entities.add(buildImportEntity(imp, sourceLines, source));
        }

        // Walk declarations
        EntityVisitor visitor = new EntityVisitor(entities, sourceLines, source);
        visitor.visit(cu, new ArrayDeque<>());

        return entities;
    }

    // ── Import extraction ────────────────────────────────────────────────

    private static Map<String, Object> buildImportEntity(
            ImportDeclaration imp, String[] sourceLines, String fullSource) {

        String fullName = imp.getNameAsString();
        String name;
        String module;

        if (imp.isAsterisk()) {
            name = "*";
            module = fullName;
        } else {
            int lastDot = fullName.lastIndexOf('.');
            if (lastDot >= 0) {
                name = fullName.substring(lastDot + 1);
                module = fullName.substring(0, lastDot);
            } else {
                name = fullName;
                module = "";
            }
        }

        int lineStart = imp.getBegin().map(p -> p.line).orElse(0);
        int lineEnd = imp.getEnd().map(p -> p.line).orElse(lineStart);
        String text = extractText(sourceLines, lineStart, lineEnd);

        Map<String, Object> entity = new LinkedHashMap<>();
        entity.put("entity_type", "import");
        entity.put("name", name);
        entity.put("line_start", lineStart);
        entity.put("line_end", lineEnd);
        entity.put("signature_hash", signatureHash(text));
        entity.put("structure_hash", structureHash(text, name));
        entity.put("calls", List.of());
        entity.put("inherits", List.of());
        entity.put("type_refs", List.of());
        entity.put("decorators", List.of());
        entity.put("imports", List.of(List.of(module, name)));
        entity.put("params", List.of());
        return entity;
    }

    // ── AST visitor ──────────────────────────────────────────────────────

    private static class EntityVisitor extends VoidVisitorAdapter<Deque<String>> {

        private final List<Map<String, Object>> entities;
        private final String[] sourceLines;
        private final String fullSource;

        EntityVisitor(List<Map<String, Object>> entities, String[] sourceLines, String fullSource) {
            this.entities = entities;
            this.sourceLines = sourceLines;
            this.fullSource = fullSource;
        }

        // ── Classes ──

        @Override
        public void visit(ClassOrInterfaceDeclaration n, Deque<String> scope) {
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> inherits = new ArrayList<>();
            // Extends
            for (ClassOrInterfaceType ext : n.getExtendedTypes()) {
                String typeName = ext.getNameAsString();
                if (!isBuiltin(typeName)) inherits.add(typeName);
            }
            // Implements
            for (ClassOrInterfaceType impl : n.getImplementedTypes()) {
                String typeName = impl.getNameAsString();
                if (!isBuiltin(typeName)) inherits.add(typeName);
            }

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "class");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", List.of());
            entity.put("inherits", inherits);
            entity.put("type_refs", List.of());
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", List.of());
            entities.add(entity);

            // Recurse into nested members
            scope.push(n.getNameAsString());
            super.visit(n, scope);
            scope.pop();
        }

        @Override
        public void visit(EnumDeclaration n, Deque<String> scope) {
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> inherits = new ArrayList<>();
            for (ClassOrInterfaceType impl : n.getImplementedTypes()) {
                String typeName = impl.getNameAsString();
                if (!isBuiltin(typeName)) inherits.add(typeName);
            }

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "class");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", List.of());
            entity.put("inherits", inherits);
            entity.put("type_refs", List.of());
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", List.of());
            entities.add(entity);

            scope.push(n.getNameAsString());
            super.visit(n, scope);
            scope.pop();
        }

        @Override
        public void visit(RecordDeclaration n, Deque<String> scope) {
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> inherits = new ArrayList<>();
            for (ClassOrInterfaceType impl : n.getImplementedTypes()) {
                String typeName = impl.getNameAsString();
                if (!isBuiltin(typeName)) inherits.add(typeName);
            }

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "class");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", List.of());
            entity.put("inherits", inherits);
            entity.put("type_refs", List.of());
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", List.of());
            entities.add(entity);

            scope.push(n.getNameAsString());
            super.visit(n, scope);
            scope.pop();
        }

        @Override
        public void visit(AnnotationDeclaration n, Deque<String> scope) {
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "class");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", List.of());
            entity.put("inherits", List.of());
            entity.put("type_refs", List.of());
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", List.of());
            entities.add(entity);

            scope.push(n.getNameAsString());
            super.visit(n, scope);
            scope.pop();
        }

        // ── Methods / Constructors ──

        @Override
        public void visit(MethodDeclaration n, Deque<String> scope) {
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> params = new ArrayList<>();
            for (var param : n.getParameters()) {
                params.add(param.getNameAsString());
            }

            List<String> calls = new ArrayList<>();
            n.findAll(MethodCallExpr.class).forEach(mc -> {
                String callName = mc.getNameAsString();
                if (!isBuiltin(callName) && !isCommonMethod(callName)) {
                    // Try to get scope (e.g., ClassName.method)
                    String scopedCall = mc.getScope()
                            .filter(s -> s instanceof NameExpr)
                            .map(s -> ((NameExpr) s).getNameAsString() + "." + callName)
                            .orElse(callName);
                    if (!calls.contains(scopedCall)) {
                        calls.add(scopedCall);
                    }
                }
            });

            // Also check for object creation calls
            n.findAll(ObjectCreationExpr.class).forEach(oc -> {
                String typeName = oc.getType().getNameAsString();
                if (!isBuiltin(typeName)) {
                    String newCall = typeName;
                    if (!calls.contains(newCall)) {
                        calls.add(newCall);
                    }
                }
            });

            List<String> typeRefs = new ArrayList<>();
            // Return type
            String returnType = n.getType().asString();
            addTypeRef(typeRefs, returnType);
            // Parameter types
            for (var param : n.getParameters()) {
                addTypeRef(typeRefs, param.getType().asString());
            }

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "function");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", calls);
            entity.put("inherits", List.of());
            entity.put("type_refs", typeRefs);
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", params);
            entities.add(entity);

            // Do NOT recurse into method body for nested declarations
            // (inner classes inside methods are rare and not typically needed)
        }

        @Override
        public void visit(ConstructorDeclaration n, Deque<String> scope) {
            String className = scope.isEmpty() ? "" : scope.peek();
            String name = scopedName(scope, n.getNameAsString());
            int lineStart = n.getBegin().map(p -> p.line).orElse(0);
            int lineEnd = n.getEnd().map(p -> p.line).orElse(lineStart);
            String text = extractText(sourceLines, lineStart, lineEnd);

            List<String> params = new ArrayList<>();
            for (var param : n.getParameters()) {
                params.add(param.getNameAsString());
            }

            List<String> calls = new ArrayList<>();
            n.findAll(MethodCallExpr.class).forEach(mc -> {
                String callName = mc.getNameAsString();
                if (!isBuiltin(callName) && !isCommonMethod(callName)) {
                    String scopedCall = mc.getScope()
                            .filter(s -> s instanceof NameExpr)
                            .map(s -> ((NameExpr) s).getNameAsString() + "." + callName)
                            .orElse(callName);
                    if (!calls.contains(scopedCall)) {
                        calls.add(scopedCall);
                    }
                }
            });

            n.findAll(ObjectCreationExpr.class).forEach(oc -> {
                String typeName = oc.getType().getNameAsString();
                if (!isBuiltin(typeName)) {
                    if (!calls.contains(typeName)) {
                        calls.add(typeName);
                    }
                }
            });

            List<String> typeRefs = new ArrayList<>();
            for (var param : n.getParameters()) {
                addTypeRef(typeRefs, param.getType().asString());
            }

            List<String> decorators = extractDecorators(n);

            Map<String, Object> entity = new LinkedHashMap<>();
            entity.put("entity_type", "function");
            entity.put("name", name);
            entity.put("line_start", lineStart);
            entity.put("line_end", lineEnd);
            entity.put("signature_hash", signatureHash(text));
            entity.put("structure_hash", structureHash(text, n.getNameAsString()));
            entity.put("calls", calls);
            entity.put("inherits", List.of());
            entity.put("type_refs", typeRefs);
            entity.put("decorators", decorators);
            entity.put("imports", List.of());
            entity.put("params", params);
            entities.add(entity);
        }
    }

    // ── Helpers ──────────────────────────────────────────────────────────

    private static String scopedName(Deque<String> scope, String name) {
        if (scope.isEmpty()) return name;
        StringBuilder sb = new StringBuilder();
        // Build from bottom of stack (outermost scope first)
        Iterator<String> it = scope.descendingIterator();
        while (it.hasNext()) {
            sb.append(it.next()).append(".");
        }
        sb.append(name);
        return sb.toString();
    }

    private static List<String> extractDecorators(NodeWithAnnotations<?> n) {
        List<String> decorators = new ArrayList<>();
        for (var ann : n.getAnnotations()) {
            String name = ann.getNameAsString();
            // Skip common Java builtins like @Override, @Deprecated
            if (!BUILTINS.contains(name)) {
                decorators.add(name);
            }
        }
        return decorators;
    }

    private static boolean isBuiltin(String name) {
        return BUILTINS.contains(name);
    }

    private static boolean isCommonMethod(String name) {
        return COMMON_METHODS.contains(name);
    }

    private static void addTypeRef(List<String> typeRefs, String typeStr) {
        // Strip generics, arrays, etc.
        // e.g., "List<UserModel>" -> "List", "UserModel"
        // e.g., "String[]" -> "String"
        String[] tokens = typeStr.split("[<>,\\[\\]\\s&?]+");
        for (String tok : tokens) {
            String cleaned = tok.trim();
            if (!cleaned.isEmpty() && !isBuiltin(cleaned)
                    && Character.isUpperCase(cleaned.charAt(0))
                    && !typeRefs.contains(cleaned)
                    && !"extends".equals(cleaned)
                    && !"super".equals(cleaned)) {
                typeRefs.add(cleaned);
            }
        }
    }

    private static String extractText(String[] lines, int lineStart, int lineEnd) {
        if (lineStart <= 0 || lineEnd <= 0 || lineStart > lines.length) {
            return "";
        }
        int end = Math.min(lineEnd, lines.length);
        StringBuilder sb = new StringBuilder();
        for (int i = lineStart - 1; i < end; i++) {
            if (i > lineStart - 1) sb.append("\n");
            sb.append(lines[i]);
        }
        return sb.toString();
    }

    // ── Hashing ─────────────────────────────────────────────────────────

    private static String signatureHash(String text) {
        return sha256Prefix(text);
    }

    private static String structureHash(String text, String name) {
        // Replace the entity name with "___" to make it structure-only
        String normalized = text.replaceFirst(Pattern.quote(name), "___");
        return sha256Prefix(normalized);
    }

    private static String sha256Prefix(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(input.getBytes(StandardCharsets.UTF_8));
            // First 6 bytes -> 12 hex chars
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < 6 && i < digest.length; i++) {
                sb.append(String.format("%02x", digest[i]));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new RuntimeException("SHA-256 not available", e);
        }
    }
}
