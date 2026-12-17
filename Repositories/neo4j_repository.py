import os
from Models.Account import Account as Neo4jAccount
from Models.Links import Links as Neo4jLinks
from Models.Node import Node as Neo4jNode
from Models.Relation import Relation as Neo4jRelation


class Neo4jRepository:
    def __init__(self, uri=None, user=None, password=None):
        self.uri = uri or os.getenv('NEO4J_URI', "neo4j://192.168.0.41")
        self.user = user or os.getenv('NEO4J_USERNAME', "neo4j")
        self.password = password or os.getenv('NEO4J_PASSWORD')
        if not self.password:
            print("ERROR: NEO4J_PASSWORD environment variable is not set!")

    # --- Accounts ---
    def get_account_list(self):
        account = Neo4jAccount(self.uri, self.user, self.password)
        try:
            return account.getList()
        finally:
            account.close()

    def check_account_exists(self, login):
        account = Neo4jAccount(self.uri, self.user, self.password)
        try:
            return account.checkIfAccountCreated(login)
        finally:
            account.close()

    def create_account(self, login):
        account = Neo4jAccount(self.uri, self.user, self.password)
        try:
            account.create(login)
        finally:
            account.close()

    # --- TreeLinks & LinkList ---
    def get_tree_links(self, login, include_archived=False):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            return link.getTreeLinks(login, include_archived=include_archived)
        finally:
            link.close()

    def get_links(self, node_id, include_archived=False):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            return link.getLinks(int(node_id), include_archived=include_archived)
        finally:
            link.close()

    # --- Links CRUD ---
    def get_link_by_id(self, link_id):
        target = str(link_id)
        for acc in self.get_account_list():
            for link in self.get_links(acc.id, include_archived=True):
                if str(link.id) == target:
                    return {
                        "id": str(link.id),
                        "accountId": str(acc.id),
                        "parentId": str(link.parent_id),
                        "name": link.name,
                        "url": link.url,
                        "description": link.description,
                        "authors": list(link.authors or []),
                        "type": link.type,
                        "clicks": link.clicks,
                    }
        return None

    def create_link(self, parent_id, name, url, description, authors, link_type="Undefined"):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            created_link_id = link.create(name, url, description, authors, link_type)
            relation = Neo4jRelation(self.uri, self.user, self.password)
            try:
                relation.create(int(parent_id), created_link_id)
            finally:
                relation.close()
            return created_link_id
        finally:
            link.close()

    def update_link(self, link_id, name, url, description, authors, link_type="Undefined"):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            return link.update(int(link_id), name, url, description, authors, link_type)
        finally:
            link.close()

    def delete_link(self, link_id):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            return link.setAsDeleted(int(link_id))
        finally:
            link.close()

    def increment_link_clicks(self, link_id):
        link = Neo4jLinks(self.uri, self.user, self.password)
        try:
            return link.incrementClicks(int(link_id))
        finally:
            link.close()

    # --- Nodes CRUD ---
    def create_node(self, parent_id, name):
        node = Neo4jNode(self.uri, self.user, self.password)
        try:
            created_node_id = node.create(name)
        finally:
            node.close()
        relation = Neo4jRelation(self.uri, self.user, self.password)
        try:
            relation.create(int(parent_id), created_node_id)
        finally:
            relation.close()
        return created_node_id

    def update_node(self, node_id, name):
        node = Neo4jNode(self.uri, self.user, self.password)
        try:
            return node.update(int(node_id), name)
        finally:
            node.close()

    def delete_node(self, node_id):
        node = Neo4jNode(self.uri, self.user, self.password)
        try:
            return node.delete(int(node_id))
        finally:
            node.close()

    def archive_node(self, node_id):
        node = Neo4jNode(self.uri, self.user, self.password)
        try:
            return node.archive(int(node_id))
        finally:
            node.close()

    def unarchive_node(self, node_id):
        node = Neo4jNode(self.uri, self.user, self.password)
        try:
            return node.unarchive(int(node_id))
        finally:
            node.close()

    # --- Relations ---
    def move_relation(self, target_parent_id, child_id):
        try:
            parent_int = int(target_parent_id)
            child_int = int(child_id)
        except (ValueError, TypeError):
            return False
        relation = Neo4jRelation(self.uri, self.user, self.password)
        try:
            return bool(relation.move(parent_int, child_int))
        finally:
            relation.close()
