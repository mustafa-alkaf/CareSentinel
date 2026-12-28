"""Typed inference failures safe for API translation."""


class ModelUnavailableError(RuntimeError):
    pass


class ModelMetadataError(RuntimeError):
    pass


class NoRecognizedSymptomsError(ValueError):
    pass
