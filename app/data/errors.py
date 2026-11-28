class DataLoadError(Exception):
    """Market data could not be fetched or parsed. Callers fall back to cached data."""
