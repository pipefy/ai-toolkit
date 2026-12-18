"""Parse tag inputs, and read the result of a tag write on a pipe or a database table."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Annotated, Any, ClassVar, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    ValidationError,
    model_validator,
)

from pipefy_sdk.exceptions import PipefyError
from pipefy_sdk.utils.organization_identifiers import looks_like_uuid


class TagResourceType(str, Enum):
    """The resources that take tags, spelled as ``TagResourceTypeEnum``."""

    PIPE = "pipe"
    DATABASE = "database"


class TagOperation(str, Enum):
    """``add`` puts tags on a resource. ``remove`` takes them off."""

    ADD = "add"
    REMOVE = "remove"

    @property
    def mutation_name(self) -> str:
        """The mutation for this operation, which is also the key of its payload."""
        if self is TagOperation.ADD:
            return "addTagsToResource"
        return "removeTagsFromResource"


def _normalize_tag_enum(raw: object) -> object:
    if isinstance(raw, (TagOperation, TagResourceType)):
        return raw
    return raw.strip().casefold() if isinstance(raw, str) else raw


def _strip_unless_blank(raw: str) -> str:
    # A blank value stays as the caller sent it, so the error can show it.
    return raw.strip() or raw


def parse_tag_name(name: str) -> str:
    """Return ``name`` without surrounding spaces.

    Raises:
        ValueError: ``name`` is blank.
    """
    stripped = name.strip()
    if not stripped:
        raise ValueError(f"name is blank: received {name!r}, expected a tag name")
    return stripped


def parse_tag_resource_type(raw: str) -> TagResourceType:
    """Parse ``pipe`` or ``database``. Case and surrounding spaces do not count.

    Raises:
        ValueError: ``raw`` is not ``pipe`` or ``database``.
    """
    try:
        return TagResourceType(_normalize_tag_enum(raw))
    except ValueError:
        raise ValueError(
            f"resource_type must be 'pipe' or 'database': received {raw!r}. "
            "Use 'database' for a database table."
        ) from None


def parse_tag_operation(raw: str) -> TagOperation:
    """Parse ``add`` or ``remove``. Case and surrounding spaces do not count.

    Raises:
        ValueError: ``raw`` is not ``add`` or ``remove``.
    """
    try:
        return TagOperation(_normalize_tag_enum(raw))
    except ValueError:
        raise ValueError(
            f"operation must be 'add' or 'remove': received {raw!r}"
        ) from None


class _TagInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    @classmethod
    def _build(cls, **fields: Any) -> Self:
        # parse() callers print str(exc), so raise the rule's own ValueError, not pydantic's summary.
        try:
            return cls(**fields)
        except ValidationError as exc:
            original = exc.errors()[0].get("ctx", {}).get("error")
            if isinstance(original, ValueError):
                raise original from None
            raise


class TaggedResource(_TagInput):
    """A pipe or a database table, addressed by its UUID."""

    resource_type: Annotated[TagResourceType, BeforeValidator(_normalize_tag_enum)]
    resource_uuid: str

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not looks_like_uuid(self.resource_uuid):
            raise ValueError(
                f"resource_uuid must be a pipe or table UUID: received "
                f"{self.resource_uuid!r}, expected a value such as "
                "'550e8400-e29b-41d4-a716-446655440000'. The API does not "
                "accept a numeric pipe id or a table id here."
            )
        return self

    @classmethod
    def parse(cls, resource_type: str, resource_uuid: str) -> TaggedResource:
        """Build from raw text. The type ignores case and surrounding spaces.

        Raises:
            ValueError: The type is not ``pipe`` or ``database``, or the UUID is
                not a UUID.
        """
        return cls._build(
            resource_type=parse_tag_resource_type(resource_type),
            resource_uuid=_strip_unless_blank(resource_uuid),
        )


class ResourceTagsChange(_TagInput):
    """Tags to add to one resource or to remove from it."""

    resource: TaggedResource
    operation: Annotated[TagOperation, BeforeValidator(_normalize_tag_enum)]
    tag_uuids: tuple[str, ...]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.tag_uuids:
            raise ValueError(
                "tag_uuids is empty: received [], expected at least one tag UUID"
            )
        for index, tag_uuid in enumerate(self.tag_uuids):
            if not tag_uuid.strip():
                raise ValueError(
                    f"tag_uuids[{index}] is blank: received {tag_uuid!r}, "
                    "expected a tag UUID"
                )
        return self

    @classmethod
    def parse(
        cls,
        *,
        resource_type: str,
        resource_uuid: str,
        operation: str,
        tag_uuids: Sequence[str],
    ) -> ResourceTagsChange:
        """Build from raw values. ``operation`` ignores case and surrounding spaces.

        Raises:
            ValueError: A value has the wrong form: see :meth:`TaggedResource.parse`,
                an operation other than ``add`` or ``remove``, or an empty or
                blank tag UUID.
        """
        return cls._build(
            resource=TaggedResource.parse(resource_type, resource_uuid),
            operation=parse_tag_operation(operation),
            tag_uuids=tuple(_strip_unless_blank(raw) for raw in tag_uuids),
        )

    def to_graphql_input(self) -> dict[str, Any]:
        """The input of ``addTagsToResource`` and ``removeTagsFromResource``."""
        return {
            "resourceType": self.resource.resource_type.value,
            "resourceUuid": self.resource.resource_uuid,
            "tagsUuids": list(self.tag_uuids),
        }


def _reject_blank_category_uuid(
    tag_category_uuid: str | None, *, when_omitted: str
) -> None:
    if tag_category_uuid is None or tag_category_uuid.strip():
        return
    raise ValueError(
        f"tag_category_uuid is blank: received {tag_category_uuid!r}, expected a "
        f"tag category UUID. Omit tag_category_uuid to {when_omitted}."
    )


class NewTag(_TagInput):
    """A tag to create. The API uses its own value for a ``None`` field."""

    name: str
    description: str | None = None
    tag_category_uuid: str | None = None
    visible_to_members: bool | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        parse_tag_name(self.name)
        _reject_blank_category_uuid(
            self.tag_category_uuid,
            when_omitted="use the default category of the organization",
        )
        return self

    @classmethod
    def parse(
        cls,
        name: str,
        *,
        description: str | None = None,
        tag_category_uuid: str | None = None,
        visible_to_members: bool | None = None,
    ) -> NewTag:
        """Build from raw values, without the spaces around the name and the category UUID.

        Raises:
            ValueError: ``name`` or ``tag_category_uuid`` is blank.
        """
        return cls._build(
            name=_strip_unless_blank(name),
            description=description,
            tag_category_uuid=(
                None
                if tag_category_uuid is None
                else _strip_unless_blank(tag_category_uuid)
            ),
            visible_to_members=visible_to_members,
        )


class TagUpdate(_TagInput):
    """New values for a tag. ``None`` keeps the current value."""

    tag_uuid: str
    name: str | None = None
    description: str | None = None
    tag_category_uuid: str | None = None
    visible_to_members: bool | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.tag_uuid.strip():
            raise ValueError(
                f"tag_uuid is blank: received {self.tag_uuid!r}, expected a tag UUID"
            )
        changes = (
            self.name,
            self.description,
            self.tag_category_uuid,
            self.visible_to_members,
        )
        if all(value is None for value in changes):
            raise ValueError(
                f"The tag update has nothing to change for tag {self.tag_uuid!r}: "
                "expected at least one of name, description, tag_category_uuid "
                "or visible_to_members"
            )
        if self.name is not None:
            parse_tag_name(self.name)
        _reject_blank_category_uuid(
            self.tag_category_uuid, when_omitted="keep the current category"
        )
        return self

    @classmethod
    def parse(
        cls,
        tag_uuid: str,
        *,
        name: str | None = None,
        description: str | None = None,
        tag_category_uuid: str | None = None,
        visible_to_members: bool | None = None,
    ) -> TagUpdate:
        """Build from raw values, without the spaces around the UUIDs and the name.

        Raises:
            ValueError: ``tag_uuid``, ``name`` or ``tag_category_uuid`` is blank,
                or nothing changes.
        """
        return cls._build(
            tag_uuid=_strip_unless_blank(tag_uuid),
            name=None if name is None else _strip_unless_blank(name),
            description=description,
            tag_category_uuid=(
                None
                if tag_category_uuid is None
                else _strip_unless_blank(tag_category_uuid)
            ),
            visible_to_members=visible_to_members,
        )

    def to_graphql_input(self) -> dict[str, Any]:
        """The ``UpdateTagInput``, with only the fields that change."""
        optional = {
            "name": self.name,
            "description": self.description,
            "tagCategoryUuid": self.tag_category_uuid,
            "visibleToMembers": self.visible_to_members,
        }
        return {
            "uuid": self.tag_uuid,
            **{key: value for key, value in optional.items() if value is not None},
        }


class ResourceTagsNotUpdatedError(PipefyError):
    """Raised when the API did not apply every tag of a :class:`ResourceTagsChange`.

    ``errors`` holds the API's messages, and ``tags`` the tags that the call
    added or removed. The API can apply part of the list, so read the tags of
    the resource again before a retry. ``code`` is ``RESOURCE_TAGS_NOT_UPDATED``.
    """

    code: ClassVar[str] = "RESOURCE_TAGS_NOT_UPDATED"

    def __init__(
        self,
        change: ResourceTagsChange,
        *,
        errors: tuple[str, ...],
        tags: tuple[dict[str, Any], ...],
    ) -> None:
        self.errors = errors
        self.tags = tags
        resource = change.resource
        message = (
            f"The API did not {change.operation.value} every tag on "
            f"{resource.resource_type.value} {resource.resource_uuid}."
        )
        if errors:
            message += " API errors: " + "; ".join(errors) + "."
        message += " Read the tags of the resource again before you retry."
        super().__init__(message)

    def details(self) -> dict[str, Any]:
        """The API errors and the changed tags, as JSON data for the MCP tool and the CLI."""
        return {"errors": list(self.errors), "tags": list(self.tags)}


def ensure_resource_tags_updated(
    change: ResourceTagsChange, payload: Mapping[str, Any] | None
) -> None:
    """Raise unless the add or remove payload reports that every tag applied.

    Raises:
        ResourceTagsNotUpdatedError: ``success`` is not true, or ``errors`` is
            not empty.
    """
    result = payload or {}
    errors = tuple(str(error) for error in result.get("errors") or ())
    if result.get("success") is True and not errors:
        return
    raise ResourceTagsNotUpdatedError(
        change, errors=errors, tags=tuple(result.get("tags") or ())
    )


class TagCategoryMismatchError(PipefyError):
    """Raised when the API created a tag in a category other than the requested one.

    The tag exists. ``tag`` holds the record that the API returned, and
    ``requested_category_uuid`` the category UUID of the call. Do not create
    the tag again: update the existing tag to change its category. ``code`` is
    ``TAG_CATEGORY_MISMATCH``.
    """

    code: ClassVar[str] = "TAG_CATEGORY_MISMATCH"

    def __init__(self, tag: Mapping[str, Any], *, requested_category_uuid: str) -> None:
        self.tag = tag
        self.requested_category_uuid = requested_category_uuid
        category = tag["tagCategory"]
        super().__init__(
            f"The API created tag {tag['uuid']} in category {category['uuid']} "
            f"({category['name']!r}), not in the requested category "
            f"{requested_category_uuid!r}. Do not create the tag again. "
            f"To change its category, update tag {tag['uuid']} with a category "
            "UUID that exists in the organization."
        )

    def details(self) -> dict[str, Any]:
        """The created tag and the requested category, as JSON data for the MCP tool and the CLI."""
        return {
            "tag": dict(self.tag),
            "requested_tag_category_uuid": self.requested_category_uuid,
        }


def ensure_tag_category_applied(
    requested_category_uuid: str | None, tag: Mapping[str, Any]
) -> None:
    """Raise when the created ``tag`` is not in the category that the caller requested.

    ``None`` leaves the category to the API, so each category passes. The
    comparison is by UUID value, so case, surrounding spaces and braces do
    not count. A value that is not a UUID is compared as text.

    Raises:
        TagCategoryMismatchError: ``tag["tagCategory"]["uuid"]`` is not
            ``requested_category_uuid``.
    """
    if requested_category_uuid is None:
        return
    if _is_same_uuid(requested_category_uuid, tag["tagCategory"]["uuid"]):
        return
    raise TagCategoryMismatchError(tag, requested_category_uuid=requested_category_uuid)


def _is_same_uuid(left: str, right: str) -> bool:
    try:
        return uuid.UUID(left.strip()) == uuid.UUID(right.strip())
    except ValueError:
        return left.strip().casefold() == right.strip().casefold()


__all__ = [
    "NewTag",
    "ResourceTagsChange",
    "ResourceTagsNotUpdatedError",
    "TagCategoryMismatchError",
    "TagOperation",
    "TagResourceType",
    "TagUpdate",
    "TaggedResource",
    "ensure_resource_tags_updated",
    "ensure_tag_category_applied",
    "parse_tag_name",
    "parse_tag_operation",
    "parse_tag_resource_type",
]
