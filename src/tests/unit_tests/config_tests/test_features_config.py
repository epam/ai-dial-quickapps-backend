import logging

from quickapp.config.application import Features, StageDisplayConfig, StageDisplayLevel
from quickapp.config.timestamp import ToolCallTimestampConfig
from quickapp.config.tools.display.tool import ToolStageConfig


class TestFeaturesConfig:
    def test_default_features_has_timestamp_enabled(self):
        features = Features()
        assert features.timestamp is not None
        assert isinstance(features.timestamp, ToolCallTimestampConfig)

    def test_timestamp_none_disables(self):
        features = Features(timestamp=None)
        assert features.timestamp is None

    def test_explicit_timestamp_config(self):
        features = Features(timestamp=ToolCallTimestampConfig())
        assert features.timestamp is not None
        assert features.timestamp.injection_strategy == "tool_call"

    def test_empty_dict_creates_default(self):
        features = Features.model_validate({})
        assert features.timestamp is not None


class TestRepresentationToolingDefault:
    def test_omitted_section_is_enabled(self):
        features = Features.model_validate({})
        assert features.representation_tooling is not None
        assert features.representation_tooling.add_attachment is True

    def test_empty_dict_is_enabled(self):
        features = Features.model_validate({"representation_tooling": {}})
        assert features.representation_tooling is not None
        assert features.representation_tooling.add_attachment is True

    def test_add_attachment_false_disables_tool(self):
        features = Features.model_validate({"representation_tooling": {"add_attachment": False}})
        assert features.representation_tooling is not None
        assert features.representation_tooling.add_attachment is False

    def test_null_disables_section(self):
        features = Features.model_validate({"representation_tooling": None})
        assert features.representation_tooling is None


class TestStageDisplayConfig:
    def test_default_level_is_info(self):
        cfg = StageDisplayConfig()
        assert cfg.level == StageDisplayLevel.INFO

    def test_default_propagate_sub_stages_is_on(self):
        cfg = StageDisplayConfig()
        assert cfg.propagate_sub_stages is True

    def test_explicit_error_level(self):
        cfg = StageDisplayConfig(level=StageDisplayLevel.ERROR)
        assert cfg.level == StageDisplayLevel.ERROR

    def test_explicit_debug_level(self):
        cfg = StageDisplayConfig(level=StageDisplayLevel.DEBUG)
        assert cfg.level == StageDisplayLevel.DEBUG

    def test_explicit_none_level(self):
        cfg = StageDisplayConfig(level=StageDisplayLevel.NONE)
        assert cfg.level == StageDisplayLevel.NONE


class TestFeaturesStageDisplay:
    def test_default_stage_display_level_is_info(self):
        features = Features()
        assert features.stage_display.level == StageDisplayLevel.INFO

    def test_stage_display_from_manifest_error(self):
        features = Features.model_validate({"stage_display": {"level": "error"}})
        assert features.stage_display.level == StageDisplayLevel.ERROR

    def test_stage_display_from_manifest_debug(self):
        features = Features.model_validate({"stage_display": {"level": "debug"}})
        assert features.stage_display.level == StageDisplayLevel.DEBUG

    def test_stage_display_from_manifest_none(self):
        features = Features.model_validate({"stage_display": {"level": "none"}})
        assert features.stage_display.level == StageDisplayLevel.NONE


class TestToolStageDeprecationWarning:
    def test_show_false_logs_deprecation_warning(self, caplog):
        with caplog.at_level(logging.WARNING, logger="quickapp.config.tools.display.tool"):
            ToolStageConfig(show=False)
        assert any("deprecated" in record.message.lower() for record in caplog.records)

    def test_show_true_no_warning(self, caplog):
        with caplog.at_level(logging.WARNING, logger="quickapp.config.tools.display.tool"):
            ToolStageConfig(show=True)
        assert not any("deprecated" in record.message.lower() for record in caplog.records)

    def test_show_default_no_warning(self, caplog):
        with caplog.at_level(logging.WARNING, logger="quickapp.config.tools.display.tool"):
            ToolStageConfig()
        assert not any("deprecated" in record.message.lower() for record in caplog.records)
