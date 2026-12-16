from flask import Response

from Resources.ApiResource import ApiResource

class AccountResource(ApiResource):
    def get(self):
        message = self.check_authorization()
        if message is not None:
            return message, 401

        print("accountresource")
        accountName = self.email
        accountExists = self.repo.check_account_exists(accountName)
        print(accountExists)
        if not accountExists:
            self.repo.create_account(accountName)
            return Response("Account created")

        return Response("Account already existed")


