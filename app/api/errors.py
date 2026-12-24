class ApiError(Exception):
    def __init__(self, status=400, code='invalid', message='Проверь введённые данные.', fields=None):
        self.status, self.code, self.message, self.fields = status, code, message, fields or {}


def conflict():
    raise ApiError(409, 'conflict', 'Данные изменились. Обнови экран и проверь изменения.')
