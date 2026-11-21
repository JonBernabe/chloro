import os
import sys

# Ensure Python can find sibling files in the backend directory securely
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

# Same Google sign-in, Gmail filter and sheet reader that main.py uses
from ui_linker import set_chloro_ui_state
from google_agent import get_google_services, check_job_emails, check_sheet_status


def generate_startup_briefing():
    print("\n[STARTUP]: Initializing secure connections to Google Cloud Platforms...")
    
    # 1. Shift UI instantly to Blue (Thinking) while contacting API endpoints
    set_chloro_ui_state("thinking")
    
    try:
        gmail_service, sheets_service = get_google_services()
    except Exception as e:
        print(f"[AUTH ERROR]: {e}")
        set_chloro_ui_state("listening")
        return

    # ---- TRACK 1: GMAIL INBOX INTELLIGENCE ----
    print("🧠 [CHLORO]: Syncing inbox payloads and filtering out automated job alerts...")
    direct_responses = check_job_emails(gmail_service)
    total_emails = len(direct_responses)

    # ---- TRACK 2: GOOGLE SHEETS WORKSPACE ANALYTICS ----
    print("🧠 [CHLORO]: Processing local application metrics from tracking matrix...")
    sheet = check_sheet_status(sheets_service)
    interviewing_companies = sheet["interviewing"]
    pending_follow_ups = sheet["pending_followup"]

    # ---- TRACK 3: CHOREOGRAPHED SYSTEM BRIEFING DELIVERY ----
    # 2. Shift UI cleanly to Purple (Answering) while compiling the final terminal report
    set_chloro_ui_state("answering")

    print("\n==================================================")
    print(" SYSTEM ONLINE — GOOD DAY, SIR")
    print("==================================================")

    # Output Email Updates First (Using Whitelist Filters)
    print(f"📬 INCOMING CORRESPONDENCE:")
    if total_emails > 0:
        print(f"   - Sir, I have isolated {total_emails} verified action item updates from recruiters:")
        for item in direct_responses:
            print(f"     🔹 From: {item['sender']}\n        Subject: {item['subject']}")
        print("\n🗣️ [CHLORO]: 'Sir, direct communications detected. Shall I read the details out loud?'")
    else:
        print(f"   - Stream isolated. Zero actionable company responses detected on this cycle.")

    # Output your Sheet Analytics
    print(f"\n📌 INTERVIEWING WITH:")
    if interviewing_companies:
        for interview in interviewing_companies:
            print(f"   - Active tracking sequence active: {interview}.")
    else:
        print(f"   - No active interview tracking profiles logged right now.")

    print(f"\n📊 WORKSPACE ANALYTICS:")
    print(f"   - There are currently {pending_follow_ups} applications pending a response matrix update.")
    print(f"   - Automated follow-up pipeline scripts stand prepared for deployment.")
    print("==================================================\n")

    # 3. Return UI safely back to Cyan (Listening/Standby) to accept user voice inputs
    set_chloro_ui_state("listening")

if __name__ == "__main__":
    generate_startup_briefing()