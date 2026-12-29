"""Example documents. They are always labelled as examples, and only added when the owner asks.

The last one is Claude's real answer to the lease, asked for with "Draft a reply" and not edited.
"""

DOCUMENTS = {
    "Cloud storage invoice.txt": """Vendor: CloudPeak Storage Inc.
Billing period: Q4 2026
Previous monthly rate: $89.00
New monthly rate: $124.50 (+39.9%)
Auto-renewal date: 2027-01-29
Includes a $50.00 priority egress add-on that was enrolled automatically.
""",
    "Apartment lease renewal.txt": """Landlord: Harborview Residential LLC
Current monthly rent: $2,150.00
Proposed 2027 monthly rent: $2,320.00 (+7.9%)
Notice deadline: 2027-01-22
Clause 14.2: the tenant may ask for a 12-month lock at a 3% cap if the request arrives before the notice deadline.
""",
    "Holiday gifts receipt.txt": """Merchant: Nordic Craft Market
Purchase date: 2026-12-24
Hand-knitted alpaca throw: $148.00
Espresso grinder: $215.00
Cedar gift box: $32.00
Total: $395.00
Return window closes: 2027-02-07
""",
    "Flight delay receipt.txt": """Carrier: Example Air, flight 842 (SFO to ORD)
Scheduled arrival 14:10, actual arrival 19:45
Meals and hotel paid out of pocket: $186.40
Claim deadline: 2027-02-24
""",
    "Reply to Apartment lease renewal.txt": """Dear Harborview Residential LLC,

Thank you for sending the lease renewal. The proposed 2027 rent is $2,320.00 a month, up from my current $2,150.00. That is an increase of 7.9%.

Under Clause 14.2, I am asking for a 12-month lock at a 3% cap. I am sending this request before the notice deadline of 22 January 2027, as the clause requires. With a 3% cap, my monthly rent for the 12-month term would be no more than $2,214.50.

Please confirm in writing that you have received this request and that the capped rent will apply. Please also send the updated renewal terms. I'm glad to sign once they reflect the lock.

Thank you for your help.

Kind regards,
[Your name]
""",
}
