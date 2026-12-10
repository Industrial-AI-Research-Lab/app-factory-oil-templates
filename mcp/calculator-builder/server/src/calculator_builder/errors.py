MAX_DETAIL_CHARS = 500


class BuildError(Exception):
    def __init__(self, stage, message):
        self.stage = stage
        super().__init__(message)


class PackageValidationError(BuildError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("validate", "Invalid calculator package")
