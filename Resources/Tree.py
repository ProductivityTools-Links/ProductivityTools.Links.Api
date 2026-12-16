from flask import Response, request
from http import HTTPStatus

from Resources.ApiResource import ApiResource


class TreeResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, HTTPStatus.UNAUTHORIZED

        data = request.get_json(silent=True) or {}
        id = data.get('id')
        nodeName = data.get('name')

        if id is not None:
            self.repo.update_node(id, nodeName)
            return Response(str(id), mimetype="text/plain", direct_passthrough=True)
        else:
            parentId = data['parentId']
            createdNodeId = self.repo.create_node(parentId, nodeName)
            return Response(str(createdNodeId), mimetype="text/plain", direct_passthrough=True)

    def delete(self):
        message = self.check_authorization()
        if message is not None:
            return message, HTTPStatus.UNAUTHORIZED
        data = request.get_json(silent=True) or {}
        id = data['id']
        self.repo.delete_node(id)
        return Response(f"Element {id} set as deleted", mimetype="text/plain", direct_passthrough=True)


class TreeArchiveResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, HTTPStatus.UNAUTHORIZED

        data = request.get_json(silent=True) or {}
        id = data.get('id')
        self.repo.archive_node(id)
        return Response(str(id), mimetype="text/plain", direct_passthrough=True)


class TreeUnarchiveResource(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, HTTPStatus.UNAUTHORIZED

        data = request.get_json(silent=True) or {}
        id = data.get('id')
        self.repo.unarchive_node(id)
        return Response(str(id), mimetype="text/plain", direct_passthrough=True)

