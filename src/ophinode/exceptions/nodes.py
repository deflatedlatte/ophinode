class InvalidAttributeNameError(Exception):
    pass

class InvalidAttributeValueError(TypeError):
    """An attribute value of a type that cannot be written as text."""
    pass

class InvalidCommentError(ValueError):
    """Comment text that would end the comment early or is not allowed.

    Comments are written as they are, so text such as "-->" cannot be
    escaped in them; like lxml, ophinode refuses it instead.
    """
    pass

class UnpreparedNodesWarning(UserWarning):
    """Nodes inside a one-shot iterator could not be prepared.

    A generator (or another one-shot iterator) found where ophinode
    cannot replace it with a list, such as inside a custom iterable, is
    not iterated during the expansion preparation stage, because that
    would leave nothing for the expansion stage. Preparables inside it
    are expanded without being prepared.
    """
