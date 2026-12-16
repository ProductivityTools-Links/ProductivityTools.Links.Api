from http import HTTPStatus
from flask import request

from Resources.ApiResource import ApiResource


class RelationResoure(ApiResource):
    def post(self):
        message = self.check_authorization()
        if message is not None:
            return message, HTTPStatus.UNAUTHORIZED

        data = request.get_json(silent=True) or {}
        raw_id = data.get('id')
        raw_target_parent_id = data.get('targetParentId')

        if (
            raw_id is None
            or raw_target_parent_id is None
            or isinstance(raw_id, bool)
            or isinstance(raw_target_parent_id, bool)
        ):
            return {'message': 'Invalid id or targetParentId'}, HTTPStatus.BAD_REQUEST

        child_id = str(raw_id).strip()
        target_parent_id = str(raw_target_parent_id).strip()
        if not child_id or not target_parent_id:
            return {'message': 'Invalid id or targetParentId'}, HTTPStatus.BAD_REQUEST

        if child_id == target_parent_id:
            return {'message': 'Cannot move node into itself'}, HTTPStatus.BAD_REQUEST

        moved = self.repo.move_relation(target_parent_id, child_id)
        if not moved:
            return {
                'message': 'Invalid move target (target missing, deleted, or descendant of source)'
            }, HTTPStatus.BAD_REQUEST

        return {}, HTTPStatus.OK
