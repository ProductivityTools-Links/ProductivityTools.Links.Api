
from flask import Response
import jsonpickle

from Resources.ApiResource import ApiResource


class LinkListResource(ApiResource):
    def get(self, id):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        result = self.repo.get_links(id)
        jsonresult = jsonpickle.encode(result, unpicklable=False)
        return Response(jsonresult, mimetype="text/json", direct_passthrough=True)

