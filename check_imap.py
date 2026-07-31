import imaplib
import os

from dotenv import load_dotenv

load_dotenv()
mail = imaplib.IMAP4_SSL(os.getenv("EMAIL_IMAP_HOST"))
mail.login(os.getenv("EMAIL_IMAP_USERNAME"), os.getenv("EMAIL_IMAP_APP_PASSWORD"))
mail.select(os.getenv("EMAIL_FOLDER", "INBOX"))
typ, data = mail.search(None, "UID 4898:4901")
print("UIDs:", data[0].split())
for num in data[0].split():
    typ, msg_data = mail.fetch(num, "(BODY[HEADER.FIELDS (SUBJECT)])")
    print("Msg", num, msg_data[0][1].decode("utf-8").strip())
