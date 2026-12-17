Contract source: `mihenk_campaign_judge.py`, a single-file GenLayer Intelligent Contract for the v0.4 runner.

It has no owner or admin. Every campaign with evidence must reach a verdict before `settle_until` (the deadline plus a settlement window fixed at deployment, 1-720 hours, 168 by default); after that `refund_expired` returns the payment to the sponsor, so funds cannot stay locked. A copy of the evidence page without the KOL's handle is treated as a page that did not load, not as a "not delivered" verdict, so a temporary error page cannot cost the KOL a delivered post.
