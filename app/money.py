from decimal import Decimal, InvalidOperation

from app.services.access import InvalidAction


ZERO = Decimal('0.00')
MAX_MONEY = Decimal('999999999999.99')


def money(value, *, optional=False, positive=False):
    if value is None and optional:
        return None
    if not isinstance(value, (str, Decimal)):
        raise InvalidAction
    try:
        amount = Decimal(value)
        if (not amount.is_finite() or amount < 0 or amount > MAX_MONEY
                or (positive and amount == 0) or amount != amount.quantize(Decimal('.01'))):
            raise InvalidAction
        return amount.quantize(Decimal('.01'))
    except (InvalidOperation, ValueError):
        raise InvalidAction from None
