"""Review preparation reuses EmployeeService validators/permissions for both transports."""
from app.excel import HEADERS,FIELDS
from app.models import Role
from app.services.access import AccessDenied,InvalidAction
from app.services.excel import identity,employee_data

OPTIONAL={'patronymic','birth_year','department','position','hired_on','comment','telegram_id'}
CLEAR=dict(zip(HEADERS,FIELDS))

def plain(person):
    fields=('id','version','first_name','last_name','patronymic','birth_day','birth_month','birth_year','department','position','hired_on','comment')
    return {f:(getattr(person,f).isoformat() if f=='hired_on' and getattr(person,f) else getattr(person,f)) for f in fields}

async def prepare(service,actor,rows,mode):
    known={identity(dict(first_name=r.first_name,last_name=r.last_name,birth_day=r.birth_day,birth_month=r.birth_month)) for r in await service.repo.identities()}
    seen=set();telegram_ids=set();result=[]
    for number,original in rows:
        data=dict(original);errors=[];before=None;after=None;identifier=None
        try:
            if data.pop('_error',None):raise InvalidAction
            if 'telegram_id' in data and actor.role!=Role.ADMIN:raise AccessDenied
            if mode=='update':
                identifier=data.pop('id',None);version=data.pop('version',None)
                person=await service.employees.get(actor.telegram_id,identifier,private=True)
                before=plain(person)
                if type(version) is not int or person.version!=version:raise InvalidAction
                if identifier in seen:raise InvalidAction
                seen.add(identifier)
                clear=data.pop('clear','')
                if not isinstance(clear,str):raise InvalidAction
                for name in filter(None,(v.strip() for v in clear.split(','))):
                    field=CLEAR.get(name)
                    if field not in OPTIONAL:raise InvalidAction
                    if field in data:raise InvalidAction
                    data[field]=None
                # Manager permissions are never inferred from matching or expanded by import.
                if 'telegram_id' in data and actor.role!=Role.ADMIN:raise AccessDenied
                linked=await service.employees.access_repo.employee_user(identifier)
                if actor.role==Role.ADMIN:before['telegram_id']=str(linked.telegram_id) if linked else None
                values=service.employees._validate(employee_data(data),person)
                after=before|{k:(v.isoformat() if k=='hired_on' and v else v) for k,v in values.items()}
                if 'telegram_id' in data:after['telegram_id']=str(data['telegram_id']) if data['telegram_id'] else None
            else:
                values=service.employees._validate(employee_data(data))
                key=identity(values)
                if key in known:errors.append('Возможный дубль имени и дня рождения.')
                known.add(key)
                after={k:(v.isoformat() if k=='hired_on' and v else v) for k,v in values.items()}
            if actor.role==Role.ADMIN and 'telegram_id' in data and after is not None:
                after['telegram_id']=str(data['telegram_id']) if data['telegram_id'] else None
            if 'telegram_id' in data and data['telegram_id'] is not None:
                value=data['telegram_id']
                if actor.role!=Role.ADMIN:raise AccessDenied
                if type(value) is not int or not 0<value<2**63 or value in telegram_ids:raise InvalidAction
                user=await service.employees.access_repo.user(value)
                if user is None or user.employee_id not in (None,identifier):raise InvalidAction
                telegram_ids.add(value)
            if mode=='update' and 'telegram_id' in data:
                current=await service.employees.access_repo.employee_user(identifier)
                if data['telegram_id'] is None:await service.employees._protect_admin(current)
                elif current and current.telegram_id!=data['telegram_id']:raise InvalidAction
                if data['telegram_id'] and not person.is_active:await service.employees._protect_admin(await service.employees.access_repo.user(data['telegram_id']))
        except (InvalidAction,AccessDenied,ValueError,TypeError):
            errors.append('Неверные поля, устаревшая ревизия или недоступная привязка. Проверь ID и права.')
        result.append(dict(number=number,employee_id=identifier,before=before,after=after,errors=errors,data=original))
    return result

def changes(row):
    data=dict(row['data']);data.pop('id',None);data.pop('version',None)
    clear=data.pop('clear','')
    for name in filter(None,(v.strip() for v in clear.split(','))):data[CLEAR[name]]=None
    if 'telegram_id' in data and str(data['telegram_id'] or '')==str((row.get('before') or {}).get('telegram_id') or ''):
        data.pop('telegram_id')
    return employee_data(data)
