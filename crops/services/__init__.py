"""
Business logic of the crops app. Views validate input, call one function here and
build the response. Errors are raised as accounts.services.exceptions.ServiceError
and turned into {"error": "..."} responses, the format the apps already use.
"""
