from flask_restful import Resource
from flask import request
import os
from google.cloud import secretmanager
from firebase_admin import auth


class ApiResource(Resource):

    # def getPassword(self):
    #     client = secretmanager.SecretManagerServiceClient()
    #     name = "projects/488456392633/secrets/neo4jpassword/versions/1"
    #     r = client.access_secret_version(request={"name": name})
    #     x = str(r.payload.data.decode("UTF-8")).strip()[4:-1]
    #     return x

    def __init__(self):
        self.uri = os.getenv('NEO4J_URI', "neo4j://192.168.0.41")
        self.user = os.getenv('NEO4J_USERNAME', "neo4j")
        self.password = os.getenv('NEO4J_PASSWORD')

        if not self.password:
            print("ERROR: NEO4J_PASSWORD environment variable is not set!")

        self.email = 'empty'

    def validate_token(self):
        return self.check_authorization() is None

    def check_authorization(self):
        auth_header = request.headers.get('Authorization') or request.headers.environ.get('HTTP_AUTHORIZATION')
        if not auth_header:
            return {'message': 'Missing Http_Authorization header1'}

        id_token = auth_header.strip()
        if id_token.lower().startswith('bearer '):
            id_token = id_token[7:].strip()
        elif id_token.lower().startswith('bearer'):
            id_token = id_token[6:].strip()

        if not id_token or id_token.lower() in ('null', 'undefined'):
            return {'message': 'Missing Http_Authorization header2'}

        try:
            decoded_token = auth.verify_id_token(id_token)
        except Exception as e:
            return {'message': str(e)}

        email = (decoded_token.get('email') or '').strip().lower()
        self.email = email
        print("check_autorization")
        allowed_emails = {'pwujczyk@google.com', 'pwujczyk@gmail.com'}
        if not decoded_token.get('email_verified', False) or email not in allowed_emails:
            return {'message': 'Forbidden: unauthorized account'}
        return None