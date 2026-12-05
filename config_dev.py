import struct


class ConfigEntry:
    def __init__(self, index: int, size: int, name: str, type_: str, description: str, value_to_meaning: dict):
        """YO"""
        self.index = index
        self.size = size
        self.name = name
        self.type_ = type_
        self.description = description
        self.value_to_meaning = value_to_meaning

    def get_value(self, config_bytes: bytes, value_to_meaning: bool = False):
        # todo possibly make all return types str and all errors return some error str
        value = struct.unpack(self.type_, config_bytes)[0]
        if value_to_meaning:
            return self.value_to_meaning.get(value, value)
        return value

    def get_value_from_full_config(self, full_config: bytes, value_to_meaning: bool = False):
        return self.get_value(full_config[self.index : self.index + self.size], value_to_meaning)

    def get_description(self):
        return self.description

    def get_name(self):
        return self.name

    def get_size(self):
        return self.size

    def get_type(self):
        return self.type_

    def get_index(self):
        return self.index

    def get_value_to_meaning_dict(self):
        return self.value_to_meaning

    def has_value_to_meaning(self):
        return bool(self.value_to_meaning)

    def to_dict(self):
        return {
            "index": self.index,
            "size": self.size,
            "name": self.name,
            "type": self.type_,
            "description": self.description,
            "value_to_meaning": self.value_to_meaning
        }