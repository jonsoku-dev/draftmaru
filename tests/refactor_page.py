"""Synthetic pages after a refactor, for the tests of the refactor planner."""
import copy


def instance_rows(nodes, card, identity, **fields):
    """An instance that looks the same as the card, with its layers."""
    def rows(node, new, parent):
        found = [{**copy.deepcopy(node), 'id': new, 'parentId': parent}]
        for child in [row for row in nodes if row.get('parentId') == node['id']]:
            found += rows(child, f"I{identity};{child['id']}", new)
        return found
    source = next(node for node in nodes if node['id'] == card)
    first, *layers = rows(source, identity, source.get('parentId'))
    return [{**first, 'type': 'INSTANCE', **fields}, *layers]
