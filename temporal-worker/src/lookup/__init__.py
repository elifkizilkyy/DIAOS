"""
Reference lookup in the literature sources (#15): the agreed interface (models.py) and one client
per source. Clients raise SourceError; the activities in src/activities/lookup_activities.py turn
it into Temporal errors, so failures are retried and stay visible.
"""
