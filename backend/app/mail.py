"""Mailversand über den lokalen MTA (sendmail/exim auf dem Webhosting). Absender per MAIL_FROM, Basis-URL per BASE_URL."""
import os, subprocess
from email.message import EmailMessage

BASE_URL = os.environ.get("BASE_URL", "https://hpk.pcmdwp.at")


def send_mail(to: str, subject: str, body: str):
    m = EmailMessage()
    m["From"] = os.environ.get("MAIL_FROM", "HPK Zeiterfassung <noreply@hpk.pcmdwp.at>"); m["To"] = to; m["Subject"] = subject
    m.set_content(body)
    # ponytail: kein Retry/Queue, der MTA puffert selbst; bei Fehler wirft das und der Aufrufer loggt
    subprocess.run(["/usr/sbin/sendmail", "-t", "-i"], input=m.as_bytes(), check=True, timeout=30)
