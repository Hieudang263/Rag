import email
import imaplib
import os

from dotenv import load_dotenv

load_dotenv()
mail = imaplib.IMAP4_SSL(os.getenv("EMAIL_IMAP_HOST"))
mail.login(os.getenv("EMAIL_IMAP_USERNAME"), os.getenv("EMAIL_IMAP_APP_PASSWORD"))
mail.select(os.getenv("EMAIL_FOLDER", "INBOX"))
typ, data = mail.search(None, "UID 4898:4901")
for num in data[0].split():
    typ, msg_data = mail.fetch(num, "(RFC822)")
    msg = email.message_from_bytes(msg_data[0][1])
    print(f"--- UID {num} ---")
    print("Subject:", msg.get("Subject"))
    for part in msg.walk():
        print(
            "  Part content-type:",
            part.get_content_type(),
            "Filename:",
            part.get_filename(),
        )
