import unicodedata
from pydantic import BaseModel, ConfigDict, field_validator
from backend.workflows import transaction


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str | None = None

    @field_validator('display_name')
    @classmethod
    def validate_name(cls, value):
        if value is None:
            return None
        if any(unicodedata.category(c).startswith('C') for c in value):
            raise ValueError('Display name cannot contain control or invisible formatting characters')
        value = value.strip()
        if len(value) > 50:
            raise ValueError('Display name must be 50 characters or fewer')
        return value or None


def read_profile(user_id):
    with transaction() as q:
        q.execute('SELECT user_id,display_name FROM public.profiles WHERE user_id=%s', (user_id,))
        return q.fetchone() or {'user_id': user_id, 'display_name': None}


def save_profile(user_id, body):
    # Identity comes only from the verified session, never a client-supplied ID.
    with transaction() as q:
        q.execute('''INSERT INTO public.profiles(user_id,display_name) VALUES (%s,%s)
                     ON CONFLICT(user_id) DO UPDATE SET display_name=EXCLUDED.display_name,
                     updated_at=clock_timestamp() RETURNING user_id,display_name''',
                  (user_id, body.display_name))
        return q.fetchone()
