class VersionConflict(Exception):
    """The caller must refetch and ask for confirmation, never overwrite silently."""
