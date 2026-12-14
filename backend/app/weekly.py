"""Wochenmail: erinnert jede Therapeutin/jeden Therapeuten an fehlende/offene Tage. Aufruf per Cron, z. B. Montag 07:00: python -m app.weekly"""
import logging
from datetime import date
from sqlalchemy import select

from .db import Session, tenant_session
from .mail import BASE_URL, send_mail
from .models import Tenant, TherapistParam, User
from .zeit import missing_days


def run(today=None):
    n = 0
    with Session() as s:
        tenants = list(s.scalars(select(Tenant)))
    for t in tenants:
        with tenant_session(t.id) as s:
            uids = [u for u in s.scalars(select(User).where(User.aktiv)) if "therapeut" in u.roles and s.scalar(select(TherapistParam.id).where(TherapistParam.user_id == u.id).limit(1))]
            for u in uids:
                miss = missing_days(s, u.id, today)
                if not miss:
                    continue
                lines = "\n".join(f"  - {m['datum']:%a %d.%m.%Y}: {m['grund']}" for m in miss)
                try:
                    send_mail(u.email, "Zeiterfassung: das fehlt noch", f"Hallo {u.name},\n\nin deiner Zeiterfassung fehlt noch:\n\n{lines}\n\nBitte unter {BASE_URL} nachtragen und einreichen.\n")
                    n += 1
                except Exception:
                    logging.exception("Wochenmail an %s fehlgeschlagen", u.email)
    return n


if __name__ == "__main__":
    print(run(), "Mails gesendet")
