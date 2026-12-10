
from Models.Links import Links
from Models.Relation import Relation
from flask import request, Response
import jsonpickle


from Resources.ApiResource import ApiResource

class LinkResource(ApiResource):
    def post(self):
        message = ApiResource.check_authorization(self)
        if (message != None):
            return message, 401

        id = request.json.get("id")
        parentId=request.json['parentId']
        name=request.json['name']
        url=request.json['url']
        description=request.json['description']
        authors=request.json.get('authors', [])
        link_type=request.json.get('type') or request.json.get('linkType') or 'Undefined'

        link=Links(self.uri,self.user,self.password)
        try:
            if id is None:
                createdLinkId=link.create(name,url,description,authors,link_type)
                relation = Relation(self.uri, self.user, self.password)
                try:
                    relation.create(parentId, createdLinkId)
                finally:
                    relation.close()
                return Response(str(createdLinkId), mimetype="text/plain", direct_passthrough=True)

            else:
                link.update(id,name,url,description,authors,link_type)
                return Response(str("updated"), mimetype="text/plain", direct_passthrough=True)
        finally:
            link.close()

    def delete(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        data = request.get_json(silent=True) or {}
        id = data.get("id")
        if id is None:
            return {'message': 'Missing link id'}, 400

        link = Links(self.uri, self.user, self.password)
        try:
            link.setAsDeleted(id)
            return Response(f"Element {id} set as deleted", mimetype="text/plain", direct_passthrough=True)
        finally:
            link.close()


class LinkClickResource(ApiResource):
    def post(self):
        message = ApiResource.check_authorization(self)
        if message is not None:
            return message, 401

        id = request.json.get("id")
        if id is None:
            return "Missing link id", 400

        link = Links(self.uri, self.user, self.password)
        try:
            clicks = link.incrementClicks(int(id))
            return Response(str(clicks), mimetype="text/plain", direct_passthrough=True)
        finally:
            link.close()




