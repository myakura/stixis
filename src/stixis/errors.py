"""Exceptions raised by Stixis during CSS tokenization, validation, and serialization."""

from typing import Any


class StixisError(ValueError):
    """Base exception for all Stixis errors."""


class StixisSyntaxError(StixisError):
    """Raised when CSS syntax or template tokenization is malformed."""


class StixisValidationError(StixisError):
    """Raised when a value or CSS token stream violates the target Value Definition Syntax."""

    def __init__(
        self,
        target: str,
        expected_syntax: str,
        invalid_value: Any,
        message: str | None = None,
    ) -> None:
        self.target = target
        self.expected_syntax = expected_syntax
        self.invalid_value = invalid_value
        if message is None:
            message = (
                f"Invalid value for {target!r}: {invalid_value!r} "
                f"(expected syntax: {expected_syntax})"
            )
        super().__init__(message)

    def __reduce__(
        self,
    ) -> (
        tuple[type[StixisValidationError], tuple[str, str, Any, str]]
        | tuple[type[StixisValidationError], tuple[str, str, Any, str], dict[str, Any]]
    ):
        args = (self.target, self.expected_syntax, self.invalid_value, str(self))
        state = {
            k: v
            for k, v in self.__dict__.items()
            if k not in ("target", "expected_syntax", "invalid_value")
        }
        if state:
            return (type(self), args, state)
        return (type(self), args)
