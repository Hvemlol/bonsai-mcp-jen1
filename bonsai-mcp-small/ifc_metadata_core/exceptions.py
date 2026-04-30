"""Structured exceptions. Tools serialize these to error responses; Claude
never sees a raw traceback."""


class IFCMetadataError(Exception):
    """Base for all errors raised by the core module."""

    code: str = "ifc_metadata_error"

    def to_dict(self) -> dict:
        return {"error": self.code, "message": str(self)}


class ElementNotFoundError(IFCMetadataError):
    code = "element_not_found"

    def __init__(self, guid: str):
        super().__init__(f"No element with GlobalId {guid!r}")
        self.guid = guid

    def to_dict(self) -> dict:
        return {**super().to_dict(), "guid": self.guid}


class InvalidValueTypeError(IFCMetadataError):
    code = "invalid_value_type"

    def __init__(self, value_type: str, value: object, reason: str = ""):
        msg = f"Value {value!r} is not valid for IFC type {value_type!r}"
        if reason:
            msg += f": {reason}"
        super().__init__(msg)
        self.value_type = value_type
        self.value = value

    def to_dict(self) -> dict:
        return {
            **super().to_dict(),
            "value_type": self.value_type,
            "value": repr(self.value),
        }


class SchemaValidationError(IFCMetadataError):
    code = "schema_validation_error"


class ProposalNotFoundError(IFCMetadataError):
    code = "proposal_not_found"

    def __init__(self, proposal_id: str):
        super().__init__(f"No proposal with id {proposal_id!r}")
        self.proposal_id = proposal_id


class ProposalExpiredError(IFCMetadataError):
    code = "proposal_expired"

    def __init__(self, proposal_id: str):
        super().__init__(f"Proposal {proposal_id!r} has expired")
        self.proposal_id = proposal_id
