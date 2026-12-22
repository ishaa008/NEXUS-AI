"""Two long, fictional documents shaped like the demo PDFs: several sections each, with the
report's key security finding in the middle rather than near the title or summary."""

LONG_HANDBOOK = "\n\n".join(
    [
        "Employee Handbook. Version 4. This handbook explains how we work, what we expect of "
        "every employee and where to find help. It applies to all full-time and part-time staff.",
        "1. Working hours. Core hours are 10:00 to 16:00. Outside core hours employees plan "
        "their own schedule with their manager. Overtime must be agreed in advance and is "
        "compensated with time off in lieu within the following month.",
        "2. Leave. Full-time employees receive 25 days of annual leave. Up to 5 unused days may "
        "be carried into the next year. Sick leave of up to 10 days a year is paid in full; a "
        "doctor's note is required after three consecutive days. Parental leave follows the "
        "statutory minimum plus four weeks of full pay.",
        "3. Remote work. Employees may work remotely up to three days a week with manager "
        "approval. A home office allowance of 400 USD is paid once. Remote staff must be "
        "reachable during core hours and attend the monthly on-site team day.",
        "4. Information security. Multi-factor authentication is mandatory for email, source "
        "control and every production system. Passwords are stored only in the company "
        "password manager. Access rights are reviewed every quarter and accounts unused for 60 "
        "days are disabled. Lost devices must be reported to IT within one hour.",
        "5. Expenses. Business travel is booked through the travel portal. Meals are reimbursed "
        "up to 60 USD a day. Receipts are required for any expense above 25 USD and claims must "
        "be submitted within 30 days.",
        "6. Conduct. We treat colleagues and customers with respect. Harassment, discrimination "
        "and retaliation are not tolerated. Concerns can be raised with a manager, HR or the "
        "anonymous ethics line, and are investigated within ten working days.",
        "7. Equipment. Each employee receives a laptop, a headset and a monitor. Equipment "
        "remains company property and is returned on the last working day.",
    ]
)

LONG_REPORT = "\n\n".join(
    [
        "Q3 Operations Report. Prepared by the operations team for the leadership review. It "
        "summarises platform reliability, customer support, security and Q4 priorities.",
        "1. Executive summary. Q3 revenue grew 12% over Q2. Platform availability was 99.95% "
        "against a 99.9% target. Support response times improved, and two major releases "
        "shipped on schedule.",
        "2. Platform reliability. There were three incidents with customer impact, all resolved "
        "within the four-hour target. The largest was a 47-minute import outage on 3 August "
        "caused by an expired certificate. Certificate expiry alerts are now in place.",
        "3. Customer support. Ticket volume rose 8% while median first response fell from 5.1 "
        "to 3.4 hours. Customer satisfaction was 4.6 out of 5. Import-related tickets remain "
        "the largest category at 31% of volume.",
        "4. Security. No data exfiltration was recorded during Q3. Two suspicious login events "
        "were investigated and closed as false positives. The quarterly access review found 7 "
        "inactive accounts with access to non-production systems; they were disabled on 30 "
        "September. MFA enforcement for production administrators was completed in September.",
        "5. Q4 priorities. Queue-aware autoscaling and alerting (platform, due 27 November). "
        "Import pipeline rewrite (data, due 11 December). Q4 access review (security, due 11 "
        "December). Support macros for the top ten ticket types (support, due 30 October).",
        "6. Data definitions. Availability is measured per minute from external probes. "
        "Response time is the median time to first human reply in business hours. Revenue is "
        "recognised monthly.",
        "7. Appendix. Release calendar, on-call rota and the list of systems in scope for the "
        "access review are kept in the operations wiki.",
    ]
)
