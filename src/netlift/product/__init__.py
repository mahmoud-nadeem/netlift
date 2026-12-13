"""NetLift's golden path: from a campaign CSV to a report, a scored list and a plan.

The package trains a T-learner and a response baseline on any campaign with three fixed
columns (``customer_id``, ``treatment``, ``outcome``) and any customer features, and
reuses ``netlift.evaluation`` for Qini and uplift@k and ``netlift.decision`` for the
decile verdicts and the campaign plan. It imports from those packages and never edits
them (ADR 0010, P4).
"""
