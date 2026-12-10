class CollectionNotifications:
    """Retired producer; tables and delivered history remain untouched."""

    def __init__(self, session):
        self.session = session

    async def plan(self, now):
        return 0

    async def manual(self, collection, operation_key):
        from app.services.access import SectionUnavailable
        raise SectionUnavailable

    async def prepare(self, row, now):
        return None, 'section_retired'
