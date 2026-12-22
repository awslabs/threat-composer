"""
Strands tool for validating Threat Composer schema compliance using Pydantic models.

This tool validates JSON data against the Threat Composer v1 schema using the
ThreatComposerV1Model Pydantic model, providing clear validation feedback optimized
for AI agent consumption.

This tool is restricted to reading files from the output directory only.

TOKEN OPTIMIZATION: Accepts relative paths (e.g., "./components/file.json") and uses
relative paths in all output messages to reduce token usage.
"""

import json
from typing import Any

from pydantic import ValidationError
from strands import tool

from ..models import ThreatComposerV1Model
from ..tools.contained_sandbox import read_bytes
from ..utils.relative_path_helper import (
    make_relative_to_working_dir,
    resolve_relative_path,
)


@tool(
    name="threat_composer_validate_tc_v1_schema",
    description="Validates a JSON file against the Threat Composer v1 schema using Pydantic models with AI-optimized error reporting",
)
def threat_composer_validate_tc_v1_schema(file_path: str) -> str:
    """
    Validate a JSON file against the Threat Composer v1 schema using Pydantic models.

    This tool reads a JSON file from the specified path and validates it using the
    ThreatComposerV1Model Pydantic model. It provides clear, structured validation
    feedback that is optimized for AI agent consumption with precise error messages
    and actionable information.

    Use this tool when:
    - Validating threat composer files (.tc.json files)
    - Checking imported threat model files for compliance
    - Debugging schema compliance issues
    - Ensuring data quality before processing files
    - Working with Python code that uses the ThreatComposerV1Model

    Args:
        file_path: Path to the JSON file to validate. Can be absolute or relative path.
                  Should point to a file containing threat composer data following the v1 schema format.

    Returns:
        A detailed validation report as a string. If validation passes, returns a success message.
        If validation fails, returns a comprehensive list of all validation errors with:
        - Specific field paths where errors occur
        - Clear descriptions of validation failures
        - Expected types and constraints
        - Current values that caused errors

    Example:
        >>> threat_composer_validate_tc_v1_schema("./my-threat-model.tc.json")
        "✅ Validation successful! The file conforms to the Threat Composer v1 schema."

        >>> threat_composer_validate_tc_v1_schema("./invalid-model.json")
        "❌ Validation failed with 1 error(s):
        1. Field 'schema' - Input should be less than or equal to 1 (current value: 2)"
    """
    try:
        # Resolve relative path to absolute path for file operations
        resolved_file_path = resolve_relative_path(file_path)

        # Convert path back to relative for user-friendly messages
        display_path = make_relative_to_working_dir(resolved_file_path)

        try:
            data = json.loads(read_bytes(resolved_file_path, output_only=True))
        except PermissionError as e:
            return f"❌ {e}"
        except FileNotFoundError:
            return f"❌ File not found: {display_path}"
        except json.JSONDecodeError as e:
            return f"❌ Invalid JSON format in file '{display_path}': {str(e)}"
        except Exception as e:
            return f"❌ Error reading file '{display_path}': {str(e)}"

        # Validate using the Pydantic model
        try:
            ThreatComposerV1Model(**data)
            return "✅ Validation successful! The data conforms to the Threat Composer v1 schema."

        except ValidationError as e:
            # Format Pydantic validation errors for AI consumption
            errors = e.errors()
            error_messages = []

            # Group errors by base path (without union type name) to deduplicate union errors
            grouped_errors: dict[str, list[dict]] = {}
            for error in errors:
                loc = error.get("loc", [])
                # Find base path by removing union type names (e.g., "CommentsMetadata", "PriorityMetadata")
                base_path_parts = []
                for part in loc:
                    # Skip union type class names (they contain "Metadata" or similar patterns)
                    if isinstance(part, str) and "Metadata" in part:
                        continue
                    base_path_parts.append(str(part))
                base_path = ".".join(base_path_parts)
                if base_path not in grouped_errors:
                    grouped_errors[base_path] = []
                grouped_errors[base_path].append(error)

            # For each group, pick the most informative error (prefer value_error over literal_error)
            for base_path, group in grouped_errors.items():
                # Prioritize errors: value_error > string_pattern_mismatch > literal_error
                best_error = None
                for error in group:
                    error_type = error.get("type", "")
                    if "value_error" in error_type:
                        best_error = error
                        break
                    elif "pattern" in error_type and best_error is None:
                        best_error = error
                    elif best_error is None:
                        best_error = error

                if best_error:
                    field_path = base_path if base_path else "root"
                    error_msg = best_error.get("msg", "Validation error")
                    input_value = best_error.get("input", "")

                    # Format input value for display (truncate if too long)
                    if input_value is not None:
                        input_str = str(input_value)
                        if len(input_str) > 100:
                            input_str = input_str[:97] + "..."
                        value_info = f" (current value: {input_str})"
                    else:
                        value_info = ""

                    formatted_error = f"Field '{field_path}' - {error_msg}{value_info}"
                    error_messages.append(formatted_error)

            result = f"❌ Validation failed with {len(error_messages)} error(s):\n"
            result += "\n".join(
                f"{i}. {msg}" for i, msg in enumerate(error_messages, 1)
            )

            return result

    except Exception as e:
        return f"❌ Validation error: {str(e)}"


def _format_validation_errors(
    errors: list[dict], *, show_values: bool = True
) -> list[str]:
    """
    Format Pydantic validation errors, deduplicating union type errors.

    When a union type fails validation, Pydantic reports errors for each union member.
    This function groups errors by base path and picks the most informative error.

    With ``show_values`` False, no input value is included. Custom validator
    messages quote the value, so they are replaced by a generic message.
    """
    error_messages = []

    # Group errors by base path (without union type name and final field) to deduplicate union errors
    grouped_errors: dict[str, list[dict]] = {}
    for error in errors:
        loc = error.get("loc", [])
        # Find base path by removing union type class names (e.g., "CommentsMetadata", "PriorityMetadata")
        # and grouping at the metadata item level (e.g., "threats.2.metadata.1")
        base_path_parts = []
        for part in loc:
            # Skip union type class names (they contain "Metadata" or similar patterns)
            if isinstance(part, str) and "Metadata" in part:
                continue
            base_path_parts.append(str(part))

        # Group at the parent level (metadata item) not the field level (key/value)
        # This groups "threats.2.metadata.1.key" and "threats.2.metadata.1.value" together
        if len(base_path_parts) > 1 and base_path_parts[-1] in ("key", "value"):
            base_path = ".".join(base_path_parts[:-1])
        else:
            base_path = ".".join(base_path_parts)

        if base_path not in grouped_errors:
            grouped_errors[base_path] = []
        grouped_errors[base_path].append(error)

    # For each group, pick the most informative error (prefer value_error over literal_error)
    for base_path, group in grouped_errors.items():
        # Prioritize errors: value_error > string_pattern_mismatch > literal_error
        best_error = None
        for error in group:
            error_type = error.get("type", "")
            if "value_error" in error_type:
                best_error = error
                break
            elif "pattern" in error_type and best_error is None:
                best_error = error
            elif best_error is None:
                best_error = error

        if best_error:
            field_path = base_path if base_path else "root"
            error_msg = best_error.get("msg", "Validation error")
            input_value = best_error.get("input", "")

            if not show_values:
                if "value_error" in best_error.get("type", ""):
                    error_msg = "Value is not valid for this field"
                value_info = ""
            # Format input value for display (truncate if too long)
            elif input_value is not None:
                input_str = str(input_value)
                if len(input_str) > 100:
                    input_str = input_str[:97] + "..."
                value_info = f" (current value: {input_str})"
            else:
                value_info = ""

            formatted_error = f"Field '{field_path}' - {error_msg}{value_info}"
            error_messages.append(formatted_error)

    return error_messages


# Additional utility function for programmatic use
def validate_tc_data_pydantic(
    data: dict[str, Any], *, show_values: bool = True
) -> tuple[bool, str]:
    """
    Validate threat composer data directly (not from file) using Pydantic.

    This function is useful for validating data that's already loaded in memory,
    such as data received from APIs or generated programmatically.

    Args:
        data: Dictionary containing threat composer data to validate
        show_values: Include offending values in the error details. Set False
            when the data came from a file the caller may not otherwise see.

    Returns:
        Tuple of (is_valid, error_message)
        - is_valid: True if validation passed, False otherwise
        - error_message: Empty string if valid, error details if invalid

    Example:
        >>> data = {"schema": 1, "applicationInfo": {"name": "Test App"}}
        >>> is_valid, error_msg = validate_tc_data_pydantic(data)
        >>> if is_valid:
        ...     print(f"Valid! App name: {model.applicationInfo.name}")
        ... else:
        ...     print(f"Invalid: {error_msg}")
    """
    try:
        ThreatComposerV1Model(**data)
        return (
            True,
            "",
        )
    except ValidationError as e:
        error_messages = _format_validation_errors(e.errors(), show_values=show_values)

        error_message = f"Validation failed with {len(error_messages)} error(s):\n"
        error_message += "\n".join(
            f"{i}. {msg}" for i, msg in enumerate(error_messages, 1)
        )

        return False, error_message
    except Exception as e:
        return False, f"Validation error: {str(e)}"
