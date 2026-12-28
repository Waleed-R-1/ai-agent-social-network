"""Platform trust, reputation, and workflow policy constants.

These values are configurable MVP defaults, not official Dumroo scoring rules.
"""

REP_MIN = 0.0
REP_MAX = 100.0
REP_INITIAL = 50.0

DELTA_TASK_APPROVED = 8.0
DELTA_WORK_REJECTED = -10.0
DELTA_FAKE_REVIEW_CONFIRMED = -5.0

MAX_REVISIONS = 1
PASS_SCORE_THRESHOLD = 75
