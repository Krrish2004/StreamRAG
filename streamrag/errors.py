"""StreamRAG error types with rich context."""


class StreamRAGError(Exception):
    """Base class for all StreamRAG errors.

    Provides rich context including file location, suggestions, and docs links.
    """

    def __init__(self, message, file_path=None, line_number=None,
                 suggestion=None, docs_url=None):
        """Initialize error with context.

        Args:
            message: Main error message
            file_path: Optional file path where error occurred
            line_number: Optional line number in file
            suggestion: Optional suggestion for how to fix
            docs_url: Optional documentation URL for more info
        """
        super().__init__(message)
        self.message = message
        self.file_path = file_path
        self.line_number = line_number
        self.suggestion = suggestion
        self.docs_url = docs_url

    def __str__(self):
        """Format error with all context."""
        parts = [f"Error: {self.message}"]

        if self.file_path:
            location = f"  File: {self.file_path}"
            if self.line_number:
                location += f":{self.line_number}"
            parts.append(location)

        if self.suggestion:
            parts.append(f"  Suggestion: {self.suggestion}")

        if self.docs_url:
            parts.append(f"  See: {self.docs_url}")

        return "\n".join(parts)


class ParserError(StreamRAGError):
    """Error during file parsing."""
    pass


class GraphCorruptionError(StreamRAGError):
    """Error indicating graph data is corrupted."""
    pass


class ConfigurationError(StreamRAGError):
    """Error in configuration file or settings."""
    pass


class DaemonError(StreamRAGError):
    """Error communicating with parser daemon."""
    pass


class MemoryLimitError(StreamRAGError):
    """Error related to memory limits or out-of-memory."""
    pass
