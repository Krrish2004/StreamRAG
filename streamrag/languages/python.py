"""Python language extractor -- wraps the existing ASTExtractor."""

from typing import List

from streamrag.extractor import ASTExtractor
from streamrag.languages.base import LanguageExtractor
from streamrag.models import ASTEntity


class PythonExtractor(LanguageExtractor):
    """Python code extractor using the stdlib ast module."""

    def __init__(self) -> None:
        """Initialize Python extractor with AST extractor."""
        self._extractor = ASTExtractor()

    @property
    def language_id(self) -> str:
        """Return language identifier.

        Returns:
            "python"
        """
        return "python"

    @property
    def supported_extensions(self) -> List[str]:
        """Return supported file extensions.

        Returns:
            List containing .py and .pyi
        """
        return [".py", ".pyi"]

    def can_handle(self, file_path: str) -> bool:
        """Check if file has .py or .pyi extension.

        Args:
            file_path: Path to file

        Returns:
            True if file has supported extension
        """
        return any(file_path.endswith(ext) for ext in self.supported_extensions)

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract entities from Python source using stdlib ast module.

        Args:
            source: Python source code
            file_path: Optional file path

        Returns:
            List of ASTEntity with functions, classes, variables, etc.
        """
        return self._extractor.extract(source, file_path=file_path)
