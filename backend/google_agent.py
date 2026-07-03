import os
import pickle
import base64
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

SCOPES = [
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/spreadsheets',
]

SPREADSHEET_ID = "1sqI20dH8f9WoM2XpmUNeVB3DjSCotP26XtNy98B0lSw"
SHEET_RANGE    = "Sheet1!A:G"

# ─────────────────────────────────────────────
# AUTH
# ─────────────────────────────────────────────

def get_google_services():
    """Authenticates via browser OAuth and returns Gmail + Sheets service objects."""
    creds      = None
    token_path = os.path.join(os.path.dirname(__file__), 'token.pickle')
    creds_path = os.path.join(os.path.dirname(__file__), 'credentials.json')

    if os.path.exists(token_path):
        with open(token_path, 'rb') as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow  = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_path, 'wb') as token:
            pickle.dump(creds, token)

    gmail_service  = build('gmail',  'v1', credentials=creds)
    sheets_service = build('sheets', 'v4', credentials=creds)
    return gmail_service, sheets_service

# ─────────────────────────────────────────────
# GMAIL — JOB EMAIL SCANNER
# ─────────────────────────────────────────────

# Automated platform senders to silently ignore
PLATFORM_BLOCKLIST = [
    "indeed", "jobstreet", "coursera", "linkedin", "glassdoor", "geeksforgeeks",
    "noreply", "no-reply", "alert", "info@", "customercare", "marketing", "newsletter",
]

# Subject must contain at least one of these to be treated as real correspondence
SUBJECT_WHITELIST = [
    "received", "confirmation", "confirmed", "interview", "schedule",
    "invitation", "offer", "update", "status", "application to",
    "thank you for applying", "next steps",
]

# Subjects containing these are immediately classified as promotional noise
PROMO_TRAP = [
    "%", "off", "refund", "promo", "discount", "cologne",
    "fragrance", "ends tonight", "cheat sheet",
]


def check_job_emails(gmail_service) -> list[dict]:
    """
    Scans inbox for real recruiter/company responses.
    Filters out platform spam, promo emails, and automated digests.
    Returns list of dicts: {sender, subject, id}
    """
    query = "is:unread (application OR interview OR offer OR job OR status OR confirmation)"

    try:
        results  = gmail_service.users().messages().list(userId='me', q=query).execute()
        messages = results.get('messages', [])

        if not messages:
            return []

        filtered_alerts = []

        for msg in messages:
            msg_data = gmail_service.users().messages().get(
                userId='me', id=msg['id'], format='metadata'
            ).execute()
            headers = msg_data.get('payload', {}).get('headers', [])

            subject = "No Subject"
            sender  = "Unknown Sender"
            for h in headers:
                if h['name'] == 'Subject': subject = h['value']
                if h['name'] == 'From':    sender  = h['value']

            sender_lower  = sender.lower()
            subject_lower = subject.lower()

            # Rule A — Block automated platform senders
            is_spam_sender = any(p in sender_lower  for p in PLATFORM_BLOCKLIST)
            # Rule B — Block promotional subject lines
            is_promo_spam  = any(p in subject_lower for p in PROMO_TRAP)

            if is_spam_sender or is_promo_spam:
                gmail_service.users().messages().batchModify(
                    userId='me',
                    body={'ids': [msg['id']], 'removeLabelIds': ['UNREAD']}
                ).execute()
                continue

            # Passthrough — must match subject whitelist to count as actionable
            is_important = any(kw in subject_lower for kw in SUBJECT_WHITELIST)

            if is_important:
                filtered_alerts.append({
                    "sender"  : sender,
                    "subject" : subject,
                    "id"      : msg['id'],
                })

            # Mark as read so it doesn't loop on the next scan
            gmail_service.users().messages().batchModify(
                userId='me',
                body={'ids': [msg['id']], 'removeLabelIds': ['UNREAD']}
            ).execute()

        return filtered_alerts

    except Exception as e:
        print(f"[GOOGLE AGENT ERROR — Gmail]: {e}")
        return []

# ─────────────────────────────────────────────
# SHEETS — JOB APPLICATION STATUS READER
# ─────────────────────────────────────────────

def check_sheet_status(sheets_service) -> dict:
    """
    Reads live job application data from your Google Sheet.

    Expected column layout (Sheet1):
      A: Company
      B: (unused)
      C: (unused)
      D: Status  (e.g. Interviewing, Applied, Pending Follow-Up, Rejected, Offer)
      E: (unused)
      F: (unused)
      G: Job Title

    Returns:
        {
            "interviewing"    : ["Job Title at Company", ...],
            "pending_followup": int,
            "applied"         : int,
            "offers"          : ["Job Title at Company", ...],
            "rejected"        : int,
            "total"           : int,
            "all_rows"        : [{"company": str, "position": str, "status": str}, ...]
        }
    """
    result = {
        "interviewing"    : [],
        "pending_followup": 0,
        "applied"         : 0,
        "offers"          : [],
        "rejected"        : 0,
        "total"           : 0,
        "all_rows"        : [],
    }

    try:
        sheet = sheets_service.spreadsheets()
        data  = sheet.values().get(
            spreadsheetId=SPREADSHEET_ID,
            range=SHEET_RANGE
        ).execute()

        rows = data.get('values', [])
        if not rows:
            return result

        # Skip header row
        for row in rows[1:]:
            if len(row) < 4:
                continue

            company   = row[0].strip() if len(row) > 0 else "Unknown Company"
            status    = row[3].strip() if len(row) > 3 else "Unknown"
            job_title = row[6].strip() if len(row) > 6 else "Position"
            label     = f"{job_title} at {company}"
            status_lc = status.lower()

            result["total"] += 1
            result["all_rows"].append({
                "company" : company,
                "position": job_title,
                "status"  : status,
            })

            if "interview" in status_lc:
                result["interviewing"].append(label)
            elif "pending" in status_lc or "follow" in status_lc:
                result["pending_followup"] += 1
            elif "offer" in status_lc:
                result["offers"].append(label)
            elif "rejected" in status_lc or "declined" in status_lc:
                result["rejected"] += 1
            elif "applied" in status_lc:
                result["applied"] += 1

    except Exception as e:
        print(f"[GOOGLE AGENT ERROR — Sheets]: {e}")

    return result

# ─────────────────────────────────────────────
# SHEETS — APPEND NEW APPLICATION ROW
# ─────────────────────────────────────────────

def update_spreadsheet(sheets_service, spreadsheet_id, company, position, status) -> bool:
    """Appends a new job application row to your tracking sheet."""
    try:
        sheets_service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=SHEET_RANGE,
            valueInputOption='USER_ENTERED',
            body={'values': [[company, "", "", status, "", "", position]]}
        ).execute()
        return True
    except Exception as e:
        print(f"[SPREADSHEETS ERROR]: {e}")
        return False