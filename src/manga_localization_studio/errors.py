"""Typed application errors that can be shown safely in the desktop UI."""


class MangaLocalizationError(Exception):
    """Base class for recoverable application errors."""


class ProjectValidationError(MangaLocalizationError):
    """A project file failed schema validation or is incompatible."""


class ImageLoadError(MangaLocalizationError):
    """An image could not be decoded."""


class PairingError(MangaLocalizationError):
    """Page pairing could not be completed."""


class RegistrationError(MangaLocalizationError):
    """Image registration could not produce a trustworthy transform."""
