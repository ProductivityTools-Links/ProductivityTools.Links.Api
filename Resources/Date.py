from flask.views import MethodView
from datetime import datetime
from flask import Response

class DateResource(MethodView):
    def get(self):
        now=datetime.now();
        dts = now.strftime("%d/%m/%Y %H:%M:%S")
        return Response(dts, mimetype="text/plain", direct_passthrough=True)