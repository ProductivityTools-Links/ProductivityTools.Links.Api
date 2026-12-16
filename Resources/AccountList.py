from flask import Response
import jsonpickle

from Resources.ApiResource import ApiResource


class AccountListResource(ApiResource):
    def get(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        result = self.repo.get_account_list()
        jsonresult = jsonpickle.encode(result, unpicklable=False)
        return Response(jsonresult, mimetype="text/json", direct_passthrough=True)

