"""Project existing Radar facts into a small, closed JSON Schema subset."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .model_gateway import Strict


class Plain(Strict):
    type: Literal["text", "json_object"] = "text"


class Schema(Strict):
    type: Literal["json_schema"]
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    description: str | None = Field(None, max_length=500)
    strict: Literal[True] = True
    definition: dict = Field(alias="schema")

    @model_validator(mode="after")
    def supported(self):
        compile_schema(self.definition)
        return self


class Text(Strict):
    format: Annotated[Plain | Schema, Field(discriminator="type")] = Field(
        default_factory=Plain
    )


def compile_schema(raw):
    """No resolvers, remote references, arbitrary regular expressions or recursion."""
    budget = 160
    definitions = raw.get("$defs", {})
    if not isinstance(definitions, dict):
        raise ValueError("Неверный словарь типов")

    def visit(item, level=0):
        nonlocal budget
        budget -= 1
        if not isinstance(item, dict) or level > 12 or budget < 0:
            raise ValueError("Слишком сложная схема ответа")
        keys = set(item) - {"title", "description"}
        if not level:
            keys.discard("$defs")
        if keys == {"$ref"}:
            ref = item["$ref"]
            if (
                not isinstance(ref, str)
                or not ref.startswith("#/$defs/")
                or ref[8:] not in definitions
            ):
                raise ValueError("Допускаются только локальные определения")
            return visit(definitions[ref[8:]], level + 1)
        if keys == {"anyOf"}:
            types = item["anyOf"]
            if (
                not isinstance(types, list)
                or len(types) != 2
                or {"type": "null"} not in types
            ):
                raise ValueError("Укажите тип значения и null")
            return {"anyOf": [visit(t, level + 1) for t in types]}
        name = item.get("type")
        if name == "object" and keys == {
            "type",
            "properties",
            "required",
            "additionalProperties",
        }:
            props = item["properties"]
            if (
                not isinstance(props, dict)
                or not props
                or item["additionalProperties"] is not False
                or not isinstance(item["required"], list)
                or sorted(props)
                != sorted(x for x in item["required"] if isinstance(x, str))
                or len(props) != len(item["required"])
            ):
                raise ValueError(
                    "Задайте все обязательные поля без дополнительных свойств"
                )
            return {
                "type": "object",
                "properties": {k: visit(v, level + 1) for k, v in props.items()},
                "required": list(props),
                "additionalProperties": False,
            }
        if name == "array" and keys == {"type", "items"}:
            return {"type": "array", "items": visit(item["items"], level + 1)}
        if name in ("null", "boolean", "string", "number", "integer") and keys == {
            "type"
        }:
            return {"type": name}
        raise ValueError("Используйте поля ответа Радара и простые типы JSON")

    schema = visit(raw)
    if schema.get("type") != "object":
        raise ValueError("В корне схемы укажите объект")
    return schema


def project(data, schema):
    if "anyOf" in schema:
        option = next(
            (s for s in schema["anyOf"] if (s.get("type") == "null") == (data is None)),
            None,
        )
        if not option:
            raise ValueError("Неподдерживаемый тип")
        return project(data, option)
    if schema["type"] == "object" and isinstance(data, dict):
        if set(schema["properties"]) - data.keys():
            raise ValueError("Поля нет в результате")
        return {k: project(data[k], v) for k, v in schema["properties"].items()}
    if schema["type"] == "array" and isinstance(data, list):
        return [project(v, schema["items"]) for v in data]
    return data


def select(data, raw):
    from jsonschema import Draft202012Validator

    schema = compile_schema(raw)
    value = project(data, schema)
    if not Draft202012Validator(schema).is_valid(value):
        raise ValueError("Запрошенные типы не соответствуют данным")
    return value
