
from flask import request, Response

from Resources.ApiResource import ApiResource


class LinkResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        data = request.get_json(silent=True) or {}
        id = data.get("id")
        parentId = data['parentId']
        name = data['name']
        url = data['url']
        description = data.get('description', '')
        authors = data.get('authors', [])
        link_type = data.get('type') or data.get('linkType') or 'Undefined'

        if id is None:
            createdLinkId = self.repo.create_link(
                parentId, name, url, description, authors, link_type
            )
            return Response(str(createdLinkId), mimetype="text/plain", direct_passthrough=True)
        else:
            self.repo.update_link(id, name, url, description, authors, link_type)
            return Response("updated", mimetype="text/plain", direct_passthrough=True)

    def delete(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        data = request.get_json(silent=True) or {}
        id = data.get("id")
        if id is None:
            return {'message': 'Missing link id'}, 400

        self.repo.delete_link(id)
        return Response(f"Element {id} set as deleted", mimetype="text/plain", direct_passthrough=True)


class LinkClickResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        data = request.get_json(silent=True) or {}
        id = data.get("id")
        if id is None or str(id).strip() == "":
            return "Missing link id", 400

        clicks = self.repo.increment_link_clicks(id)
        return Response(str(clicks), mimetype="text/plain", direct_passthrough=True)




