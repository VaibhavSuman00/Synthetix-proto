from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from utils.render_profiles import load_default_render_profile, render_profile_css_asset
from utils.ui_scaffold import build_ui_scaffold_package


_REPO_ROOT = Path(__file__).resolve().parent.parent
_SYNTHETIX_UI_CSS_PATH = _REPO_ROOT / "assets" / "ui" / "synthetix-ui.css"


def build_deterministic_component_artifact(
    component: dict[str, Any],
    component_handoff: dict[str, Any] | None,
    modernization_language: str = "",
) -> dict[str, Any] | None:
    handoff = component_handoff if isinstance(component_handoff, dict) else {}
    language = _normalize_language(str(modernization_language or component.get("language", "")))
    if language != "csharp":
        return None

    auth_profile = _auth_profile(component, handoff)
    if auth_profile:
        return _build_csharp_auth_slice(component, handoff, auth_profile)

    screen_scaffold_profile = _screen_scaffold_profile(component, handoff)
    if screen_scaffold_profile:
        return _build_csharp_screen_scaffold_slice(component, handoff, screen_scaffold_profile)

    experience_shell_profile = _experience_shell_profile(component, handoff)
    if experience_shell_profile:
        return _build_csharp_experience_shell_slice(component, handoff, experience_shell_profile)

    return None


def build_deterministic_ui_scaffold_artifact(
    component: dict[str, Any],
    component_handoff: dict[str, Any] | None,
    modernization_language: str = "",
) -> dict[str, Any] | None:
    handoff = component_handoff if isinstance(component_handoff, dict) else {}
    language = _normalize_language(str(modernization_language or component.get("language", "")))
    if language != "csharp":
        return None
    screen_scaffold_profile = _screen_scaffold_profile(component, handoff)
    if not screen_scaffold_profile:
        return None
    return _build_csharp_screen_scaffold_slice(component, handoff, screen_scaffold_profile)


def build_deterministic_ui_developer_artifact(
    component: dict[str, Any],
    component_handoff: dict[str, Any] | None,
    prebuilt_ui_impl: dict[str, Any] | None,
    modernization_language: str = "",
) -> dict[str, Any] | None:
    handoff = component_handoff if isinstance(component_handoff, dict) else {}
    prebuilt = prebuilt_ui_impl if isinstance(prebuilt_ui_impl, dict) else {}
    language = _normalize_language(str(modernization_language or component.get("language", "")))
    if language != "csharp":
        return None
    screen_scaffold_profile = _screen_scaffold_profile(component, handoff)
    if not screen_scaffold_profile:
        return None
    return _build_csharp_ui_developer_slice(component, handoff, screen_scaffold_profile, prebuilt)


def _normalize_language(value: str) -> str:
    lowered = str(value or "").strip().lower()
    if lowered in {"c#", "csharp", "c sharp"}:
        return "csharp"
    return lowered


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _normalize_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _pascal_identifier(value: str) -> str:
    pieces = re.findall(r"[A-Za-z0-9]+", str(value or ""))
    return "".join(piece[:1].upper() + piece[1:] for piece in pieces) or "GeneratedComponent"


def _loc(code: str) -> int:
    return max(1, len(str(code).splitlines()))


def _synthetix_ui_css() -> str:
    return _SYNTHETIX_UI_CSS_PATH.read_text(encoding="utf-8")


def _ui_style_asset() -> tuple[str, str]:
    profile_css = render_profile_css_asset(load_default_render_profile())
    if profile_css:
        filename, css_text = profile_css
        base_css = _synthetix_ui_css().strip()
        profile_text = str(css_text or "").strip()
        if base_css and profile_text and profile_text != base_css:
            return (
                filename,
                f"{base_css}\n\n/* Render profile overlay: enterprise-neutral */\n\n{profile_text}\n",
            )
        return filename, profile_text or base_css
    return "synthetix-ui.css", _synthetix_ui_css()


def _contract_fields(contract: dict[str, Any], key: str) -> list[str]:
    direct = contract.get(key, [])
    if isinstance(direct, list) and direct:
        return [
            str(field.get("name", "")).strip()
            for field in direct
            if isinstance(field, dict) and str(field.get("name", "")).strip()
        ]
    spec_content = contract.get("spec_content", {})
    if not isinstance(spec_content, dict):
        return []
    body_key = "request_body" if key == "request_fields" else "response_body"
    body = spec_content.get(body_key, {})
    if not isinstance(body, dict):
        return []
    shape = body.get("shape", {})
    fields = shape.get("fields", []) if isinstance(shape, dict) else []
    if not isinstance(fields, list):
        return []
    return [
        str(field.get("name", "")).strip()
        for field in fields
        if isinstance(field, dict) and str(field.get("name", "")).strip()
    ]


def _auth_profile(component: dict[str, Any], handoff: dict[str, Any]) -> dict[str, Any] | None:
    contracts = handoff.get("interface_contracts", [])
    if not isinstance(contracts, list):
        contracts = []
    chosen_contract: dict[str, Any] | None = None
    for contract in contracts:
        if not isinstance(contract, dict):
            continue
        path = str(contract.get("path", "")).strip().lower()
        method = str(contract.get("method", "")).strip().upper()
        if method != "POST":
            continue
        if any(token in path for token in ("/auth/login", "/login", "/session/login", "/identity/login")):
            chosen_contract = contract
            break
    if chosen_contract is None:
        return None

    ownership = handoff.get("data_ownership", [])
    ownership_text = " ".join(
        str(item.get("entity_name", "") or item.get("name", "")).strip().lower()
        for item in ownership
        if isinstance(item, dict)
    )
    brownfield = handoff.get("brownfield_context", {})
    rules = brownfield.get("business_rules", []) if isinstance(brownfield, dict) else []
    rule_text = " ".join(
        " ".join(
            [
                str(rule.get("statement", "")).strip(),
                str(rule.get("description", "")).strip(),
                str(rule.get("implementation_note", "")).strip(),
            ]
        ).lower()
        for rule in rules
        if isinstance(rule, dict)
    )
    component_name = str(component.get("name") or handoff.get("component_name") or "").strip().lower()
    auth_signals = " ".join([ownership_text, rule_text, component_name, str(chosen_contract.get("path", "")).lower()])
    if not any(token in auth_signals for token in ("auth", "login", "credential", "session", "identity", "token")):
        return None

    request_fields = _contract_fields(chosen_contract, "request_fields") or ["username", "password"]
    response_fields = _contract_fields(chosen_contract, "response_fields") or ["token", "expires_at"]
    anchors = brownfield.get("regression_test_anchors", []) if isinstance(brownfield, dict) else []
    expected_output = ""
    for anchor in anchors:
        if not isinstance(anchor, dict):
            continue
        target_endpoint = str(anchor.get("target_endpoint", "")).strip()
        if target_endpoint == str(chosen_contract.get("path", "")).strip():
            expected_output = str(anchor.get("expected_output", "")).strip()
            break

    return {
        "contract_path": str(chosen_contract.get("path", "")).strip() or "/auth/login",
        "contract_method": str(chosen_contract.get("method", "")).strip().upper() or "POST",
        "request_fields": request_fields,
        "response_fields": response_fields,
        "expected_output": expected_output or "Returns an authenticated session payload with a JWT token and expiry.",
    }


def _screen_scaffold_profile(component: dict[str, Any], handoff: dict[str, Any]) -> dict[str, Any] | None:
    component_type = str(component.get("type") or "").strip().lower()
    if component_type != "frontend":
        return None
    screen_contracts = handoff.get("screen_contracts", [])
    scaffold_contracts = handoff.get("ui_scaffold_contracts", [])
    if not isinstance(screen_contracts, list) or not screen_contracts:
        return None
    if not isinstance(scaffold_contracts, list) or not scaffold_contracts:
        return None
    scaffold_by_id = {
        _normalize_text(contract.get("screen_id")): contract
        for contract in scaffold_contracts
        if isinstance(contract, dict) and _normalize_text(contract.get("screen_id"))
    }
    grouped_screens: dict[str, list[dict[str, Any]]] = {}
    for contract in screen_contracts:
        if not isinstance(contract, dict):
            continue
        screen_id = _normalize_text(contract.get("screen_id"))
        scaffold = scaffold_by_id.get(screen_id)
        if not scaffold:
            continue
        canonical_id = screen_id.replace("closeacount", "closeaccount")
        grouped_screens.setdefault(canonical_id, []).append(
            {"screen_contract": contract, "ui_scaffold_contract": scaffold}
        )
    screens: list[dict[str, Any]] = []
    for entries in grouped_screens.values():
        ranked = sorted(
            entries,
            key=lambda row: (
                len(_as_list(_as_dict(row.get("screen_contract")).get("fields"))),
                len(_as_list(_as_dict(row.get("screen_contract")).get("events"))),
                len(_as_list(_as_dict(row.get("screen_contract")).get("source_refs"))),
            ),
            reverse=True,
        )
        selected = copy.deepcopy(ranked[0])
        if len(entries) > 1:
            duplicate_ids = [
                str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip()
                for item in entries
                if str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip()
            ]
            selected["source_typos"] = duplicate_ids
        screens.append(selected)
    if not screens:
        return None
    return {
        "screens": screens,
        "component_name": str(component.get("name") or handoff.get("component_name") or "UiScaffold").strip(),
    }


def _experience_shell_profile(component: dict[str, Any], handoff: dict[str, Any]) -> dict[str, Any] | None:
    component_name = str(component.get("name") or handoff.get("component_name") or "").strip().lower()
    contracts = handoff.get("interface_contracts", [])
    if not isinstance(contracts, list):
        contracts = []
    shell_contracts: list[dict[str, Any]] = []
    for contract in contracts:
        if not isinstance(contract, dict):
            continue
        path = str(contract.get("path", "")).strip().lower()
        method = str(contract.get("method", "")).strip().upper()
        if method != "GET":
            continue
        if any(token in path for token in ("/experienceshell/splash", "/experienceshell/menu", "/experienceshell/mdi")):
            shell_contracts.append(contract)
    brownfield = handoff.get("brownfield_context", {})
    anchors = brownfield.get("regression_test_anchors", []) if isinstance(brownfield, dict) else []
    anchor_paths = [
        str(anchor.get("target_endpoint", "")).strip().lower()
        for anchor in anchors
        if isinstance(anchor, dict) and str(anchor.get("target_endpoint", "")).strip()
    ]
    signal_text = " ".join(
        [
            component_name,
            " ".join(str(c.get("path", "")).strip().lower() for c in shell_contracts),
            " ".join(anchor_paths),
        ]
    )
    if not shell_contracts and not any(
        token in signal_text for token in ("/experienceshell/splash", "/experienceshell/menu", "/experienceshell/mdi")
    ):
        return None
    if not any(token in signal_text for token in ("experienceshell", "splash", "menu", "mdi")):
        return None

    endpoints: list[dict[str, str]] = []
    for contract in shell_contracts:
        path = str(contract.get("path", "")).strip() or "/experienceshell/shell"
        expected_output = ""
        for anchor in anchors:
            if not isinstance(anchor, dict):
                continue
            if str(anchor.get("target_endpoint", "")).strip() == path:
                expected_output = str(anchor.get("expected_output", "")).strip()
                break
        endpoints.append(
            {
                "path": path,
                "name": path.rsplit("/", 1)[-1] or "shell",
                "expected_output": expected_output or f"Returns the {path.rsplit('/', 1)[-1]} shell state for the legacy navigation flow.",
            }
        )
    if not endpoints:
        endpoints = [
            {"path": "/experienceshell/splash", "name": "splash", "expected_output": "Returns the splash shell state."},
            {"path": "/experienceshell/menu", "name": "menu", "expected_output": "Returns the main navigation shell state."},
            {"path": "/experienceshell/mdi", "name": "mdi", "expected_output": "Returns the multi-document workspace shell state."},
        ]
    return {"endpoints": endpoints}


def _cs_type(field_name: str) -> str:
    normalized = _normalize_text(field_name)
    if normalized in {"expiresat", "expiry", "expiration", "postingdate"}:
        return "DateTimeOffset"
    if normalized in {"isactive", "updated", "locked", "success"}:
        return "bool"
    if normalized in {"interestamount", "amount", "balance", "currentbalance", "interestrate"}:
        return "decimal"
    if normalized in {"attemptcount", "recordcount", "userid", "failedattemptcount", "failurethreshold"}:
        return "int"
    return "string"


def _property_name(field_name: str) -> str:
    cleaned = _pascal_identifier(field_name)
    if cleaned and cleaned[0].isdigit():
        cleaned = f"Field{cleaned}"
    return cleaned


def _record_signature(field_names: list[str], *, request: bool = False) -> str:
    properties = []
    for name in field_names:
        attrs = [f'[property: System.Text.Json.Serialization.JsonPropertyName("{name}")]']
        if request and _cs_type(name) == "string":
            attrs.append("[property: System.ComponentModel.DataAnnotations.Required]")
            attrs.append("[property: System.ComponentModel.DataAnnotations.MaxLength(256)]")
        properties.append(f'{" ".join(attrs)} {_cs_type(name)} {_property_name(name)}')
    return ", ".join(properties) if properties else ""


def _response_assignment(field_names: list[str]) -> str:
    assignments: list[str] = []
    for name in field_names:
        normalized = _normalize_text(name)
        prop = _property_name(name)
        if normalized == "token":
            assignments.append(f"{prop}: token")
        elif normalized == "expiresat":
            assignments.append(f"{prop}: expiresAt")
        elif normalized == "userid":
            assignments.append(f"{prop}: credential.UserId")
        elif _cs_type(name) == "bool":
            assignments.append(f"{prop}: true")
        elif _cs_type(name) == "DateTimeOffset":
            assignments.append(f"{prop}: expiresAt")
        elif _cs_type(name) == "decimal":
            assignments.append(f"{prop}: 0m")
        elif _cs_type(name) == "int":
            assignments.append(f"{prop}: credential.UserId")
        else:
            assignments.append(f"{prop}: credential.Username")
    return ", ".join(assignments)


def _find_field(field_names: list[str], desired: str, default: str) -> str:
    for name in field_names:
        if _normalize_text(name) == _normalize_text(desired):
            return name
    return default


def _escape_csharp_string(value: str) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _build_csharp_auth_slice(
    component: dict[str, Any],
    handoff: dict[str, Any],
    auth_profile: dict[str, Any],
) -> dict[str, Any]:
    component_name = str(component.get("name") or handoff.get("component_name") or "AuthenticationService").strip()
    namespace = _pascal_identifier(component_name)
    contract_path = auth_profile["contract_path"]
    request_fields = list(auth_profile["request_fields"])
    response_fields = list(auth_profile["response_fields"])
    expected_output = str(auth_profile["expected_output"]).strip()
    login_route_name = "Login"
    project_file = f"{component_name}.csproj"
    test_project_file = f"Tests/{component_name}.Tests.csproj"

    username_field = _find_field(request_fields, "username", request_fields[0] if request_fields else "username")
    password_field = _find_field(
        request_fields,
        "password",
        request_fields[1] if len(request_fields) > 1 else (request_fields[0] if request_fields else "password"),
    )
    username_prop = _property_name(username_field)
    password_prop = _property_name(password_field)
    token_prop = _property_name(_find_field(response_fields, "token", response_fields[0] if response_fields else "token"))
    expires_prop = _property_name(
        _find_field(response_fields, "expires_at", response_fields[-1] if response_fields else "expires_at")
    )

    models_code = f"""namespace {namespace}.Models;

public static class AuthRoutes
{{
    public const string {login_route_name} = "{contract_path}";
}}

public sealed record LoginRequest({_record_signature(request_fields, request=True)});

public sealed record LoginResponse({_record_signature(response_fields)});

public sealed record UserCredentialRecord(
    int UserId,
    string Username,
    string PasswordHash,
    bool IsActive,
    int FailedAttemptCount);

public sealed class AuthTokenOptions
{{
    public string Issuer {{ get; init; }} = "synthetix-auth";
    public string Audience {{ get; init; }} = "modernized-app";
    public string SigningKey {{ get; init; }} = string.Empty;
    public int ExpiryMinutes {{ get; init; }} = 30;
}}

public sealed class AuthLockoutOptions
{{
    public int FailureThreshold {{ get; init; }} = 5;
}}
"""

    service_contract_code = f"""using {namespace}.Models;

namespace {namespace}.Services;

public interface IAuthenticationService
{{
    Task<LoginResponse> LoginAsync(LoginRequest request, CancellationToken cancellationToken);
}}
"""

    token_issuer_code = f"""using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using {namespace}.Models;
using Microsoft.IdentityModel.Tokens;

namespace {namespace}.Services;

public interface ITokenIssuer
{{
    (string Token, DateTimeOffset ExpiresAt) IssueToken(UserCredentialRecord credential);
}}

public sealed class JwtTokenIssuer : ITokenIssuer
{{
    private readonly AuthTokenOptions _options;
    private readonly JwtSecurityTokenHandler _tokenHandler = new();
    private readonly SigningCredentials _signingCredentials;

    public JwtTokenIssuer(AuthTokenOptions options)
    {{
        _options = options;
        var keyBytes = Encoding.UTF8.GetBytes(_options.SigningKey);
        if (keyBytes.Length < 32)
        {{
            throw new InvalidOperationException("AUTH_TOKEN_SIGNING_KEY must be at least 32 bytes.");
        }}
        _signingCredentials = new SigningCredentials(
            new SymmetricSecurityKey(keyBytes),
            SecurityAlgorithms.HmacSha256);
    }}

    public (string Token, DateTimeOffset ExpiresAt) IssueToken(UserCredentialRecord credential)
    {{
        var expiresAt = DateTimeOffset.UtcNow.AddMinutes(_options.ExpiryMinutes);
        var descriptor = new SecurityTokenDescriptor
        {{
            Subject = new ClaimsIdentity(
                [
                    new Claim(JwtRegisteredClaimNames.Sub, credential.UserId.ToString()),
                    new Claim(JwtRegisteredClaimNames.UniqueName, credential.Username),
                    new Claim(JwtRegisteredClaimNames.Jti, Guid.NewGuid().ToString("N")),
                ]),
            Issuer = _options.Issuer,
            Audience = _options.Audience,
            Expires = expiresAt.UtcDateTime,
            SigningCredentials = _signingCredentials,
        }};
        var token = _tokenHandler.CreateToken(descriptor);
        return (_tokenHandler.WriteToken(token), expiresAt);
    }}
}}
"""

    hash_verifier_code = f"""using System.Security.Cryptography;

namespace {namespace}.Services;

public interface IPasswordHashVerifier
{{
    bool Verify(string providedPassword, string storedHash);
}}

public sealed class PasswordHashVerifier : IPasswordHashVerifier
{{
    public bool Verify(string providedPassword, string storedHash)
    {{
        if (string.IsNullOrWhiteSpace(providedPassword) || string.IsNullOrWhiteSpace(storedHash))
        {{
            return false;
        }}

        var segments = storedHash.Split('.', 3, StringSplitOptions.TrimEntries);
        if (segments.Length != 3)
        {{
            return false;
        }}

        if (!int.TryParse(segments[0], out var iterations))
        {{
            return false;
        }}

        try
        {{
            var salt = Convert.FromBase64String(segments[1]);
            var expected = Convert.FromBase64String(segments[2]);
            var actual = Rfc2898DeriveBytes.Pbkdf2(
                providedPassword,
                salt,
                iterations,
                HashAlgorithmName.SHA256,
                expected.Length);
            return CryptographicOperations.FixedTimeEquals(actual, expected);
        }}
        catch (FormatException)
        {{
            return false;
        }}
    }}
}}
"""

    lockout_contract_code = f"""using {namespace}.Models;

namespace {namespace}.Services;

public interface ILoginLockoutPolicy
{{
    Task RegisterFailureAsync(UserCredentialRecord credential, CancellationToken cancellationToken);
    Task ResetAsync(UserCredentialRecord credential, CancellationToken cancellationToken);
}}
"""

    lockout_impl_code = f"""using {namespace}.Data;
using {namespace}.Models;

namespace {namespace}.Services;

public sealed class DatabaseLoginLockoutPolicy : ILoginLockoutPolicy
{{
    private readonly IUserCredentialRepository _repository;
    private readonly AuthLockoutOptions _options;

    public DatabaseLoginLockoutPolicy(IUserCredentialRepository repository, AuthLockoutOptions options)
    {{
        _repository = repository;
        _options = options;
    }}

    public Task RegisterFailureAsync(UserCredentialRecord credential, CancellationToken cancellationToken)
    {{
        return RegisterFailureCoreAsync(credential, cancellationToken);
    }}

    public Task ResetAsync(UserCredentialRecord credential, CancellationToken cancellationToken)
    {{
        return _repository.ResetFailedAttemptsAsync(credential.UserId, cancellationToken);
    }}

    private async Task RegisterFailureCoreAsync(UserCredentialRecord credential, CancellationToken cancellationToken)
    {{
        var failedAttempts = await _repository.IncrementFailedAttemptsAsync(credential.UserId, cancellationToken);
        if (failedAttempts >= _options.FailureThreshold)
        {{
            await _repository.DeactivateUserAsync(credential.UserId, cancellationToken);
        }}
    }}
}}
"""

    auth_service_code = f"""using {namespace}.Data;
using {namespace}.Models;

namespace {namespace}.Services;

public sealed class CredentialAuthenticationService : IAuthenticationService
{{
    private readonly IUserCredentialRepository _repository;
    private readonly IPasswordHashVerifier _passwordHashVerifier;
    private readonly ITokenIssuer _tokenIssuer;
    private readonly ILoginLockoutPolicy _lockoutPolicy;

    public CredentialAuthenticationService(
        IUserCredentialRepository repository,
        IPasswordHashVerifier passwordHashVerifier,
        ITokenIssuer tokenIssuer,
        ILoginLockoutPolicy lockoutPolicy)
    {{
        _repository = repository;
        _passwordHashVerifier = passwordHashVerifier;
        _tokenIssuer = tokenIssuer;
        _lockoutPolicy = lockoutPolicy;
    }}

    public async Task<LoginResponse> LoginAsync(LoginRequest request, CancellationToken cancellationToken)
    {{
        if (string.IsNullOrWhiteSpace(request.{username_prop}) || string.IsNullOrWhiteSpace(request.{password_prop}))
        {{
            throw new UnauthorizedAccessException("Credentials are required.");
        }}

        var username = request.{username_prop}.Trim();
        if (username.Length > 256 || request.{password_prop}.Length > 256)
        {{
            throw new UnauthorizedAccessException("Credentials exceed allowed bounds.");
        }}

        var credential = await _repository.FindByUsernameAsync(username, cancellationToken);
        if (credential is null || !credential.IsActive)
        {{
            throw new UnauthorizedAccessException("Credential record not found or inactive.");
        }}

        if (!_passwordHashVerifier.Verify(request.{password_prop}, credential.PasswordHash))
        {{
            await _lockoutPolicy.RegisterFailureAsync(credential, cancellationToken);
            throw new UnauthorizedAccessException("Credential verification failed.");
        }}

        await _lockoutPolicy.ResetAsync(credential, cancellationToken);
        var (token, expiresAt) = _tokenIssuer.IssueToken(credential);
        return new LoginResponse({_response_assignment(response_fields)});
    }}
}}
"""

    repository_contract_code = f"""using {namespace}.Models;

namespace {namespace}.Data;

public interface IUserCredentialRepository
{{
    Task<UserCredentialRecord?> FindByUsernameAsync(string username, CancellationToken cancellationToken);
    Task<int> IncrementFailedAttemptsAsync(int userId, CancellationToken cancellationToken);
    Task DeactivateUserAsync(int userId, CancellationToken cancellationToken);
    Task ResetFailedAttemptsAsync(int userId, CancellationToken cancellationToken);
}}
"""

    repository_options_code = f"""namespace {namespace}.Data;

public sealed class PostgresCredentialRepositoryOptions
{{
    private static readonly System.Text.RegularExpressions.Regex ValidTableName =
        new("^[A-Za-z_][A-Za-z0-9_]*$", System.Text.RegularExpressions.RegexOptions.Compiled);

    private string _tableName = "user_credentials";

    public string TableName
    {{
        get => _tableName;
        init
        {{
            var candidate = string.IsNullOrWhiteSpace(value) ? "user_credentials" : value.Trim();
            _tableName = ValidTableName.IsMatch(candidate)
                ? candidate
                : throw new ArgumentException($"Invalid table name: {{value}}");
        }}
    }}
}}
"""

    connection_factory_code = f"""using Npgsql;

namespace {namespace}.Data;

public interface INpgsqlConnectionFactory
{{
    Task<NpgsqlConnection> OpenConnectionAsync(CancellationToken cancellationToken);
}}

public sealed class NpgsqlConnectionFactory : INpgsqlConnectionFactory
{{
    private readonly string _connectionString;

    public NpgsqlConnectionFactory(IConfiguration configuration)
    {{
        _connectionString =
            configuration["AUTH_DB_CONNECTION_STRING"]
            ?? configuration.GetConnectionString("AuthenticationDatabase")
            ?? throw new InvalidOperationException("AUTH_DB_CONNECTION_STRING is required.");
    }}

    public async Task<NpgsqlConnection> OpenConnectionAsync(CancellationToken cancellationToken)
    {{
        var connection = new NpgsqlConnection(_connectionString);
        await connection.OpenAsync(cancellationToken);
        return connection;
    }}
}}
"""

    repository_impl_code = f"""using {namespace}.Models;
using Npgsql;

namespace {namespace}.Data;

public sealed class PostgresUserCredentialRepository : IUserCredentialRepository
{{
    private readonly INpgsqlConnectionFactory _connectionFactory;
    private readonly PostgresCredentialRepositoryOptions _options;

    public PostgresUserCredentialRepository(
        INpgsqlConnectionFactory connectionFactory,
        PostgresCredentialRepositoryOptions options)
    {{
        _connectionFactory = connectionFactory;
        _options = options;
    }}

    public async Task<UserCredentialRecord?> FindByUsernameAsync(string username, CancellationToken cancellationToken)
    {{
        await using var connection = await _connectionFactory.OpenConnectionAsync(cancellationToken);
        var commandText =
            $"select user_id, username, password_hash, is_active, coalesce(failed_attempt_count, 0) " +
            $"from {{_options.TableName}} where username = @username limit 1;";
        await using var command = new NpgsqlCommand(commandText, connection);
        command.Parameters.AddWithValue("username", username);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
        {{
            return null;
        }}

        return new UserCredentialRecord(
            reader.GetInt32(0),
            reader.GetString(1),
            reader.GetString(2),
            reader.GetBoolean(3),
            reader.GetInt32(4));
    }}

    internal static string BuildIncrementFailedAttemptsCommandText(string tableName) => $@"
            update {{tableName}}
               set failed_attempt_count = coalesce(failed_attempt_count, 0) + 1
             where user_id = @userId
         returning coalesce(failed_attempt_count, 0);";

    internal static string BuildDeactivateUserCommandText(string tableName) =>
        $"update {{tableName}} set is_active = false where user_id = @userId;";

    internal static string BuildResetFailedAttemptsCommandText(string tableName) =>
        $"update {{tableName}} set failed_attempt_count = 0 where user_id = @userId;";

    public async Task<int> IncrementFailedAttemptsAsync(int userId, CancellationToken cancellationToken)
    {{
        await using var connection = await _connectionFactory.OpenConnectionAsync(cancellationToken);
        var commandText = BuildIncrementFailedAttemptsCommandText(_options.TableName);
        await using var command = new NpgsqlCommand(commandText, connection);
        command.Parameters.AddWithValue("userId", userId);
        var result = await command.ExecuteScalarAsync(cancellationToken);
        return result is int count ? count : Convert.ToInt32(result);
    }}

    public async Task DeactivateUserAsync(int userId, CancellationToken cancellationToken)
    {{
        await using var connection = await _connectionFactory.OpenConnectionAsync(cancellationToken);
        var commandText = BuildDeactivateUserCommandText(_options.TableName);
        await using var command = new NpgsqlCommand(commandText, connection);
        command.Parameters.AddWithValue("userId", userId);
        await command.ExecuteNonQueryAsync(cancellationToken);
    }}

    public async Task ResetFailedAttemptsAsync(int userId, CancellationToken cancellationToken)
    {{
        await using var connection = await _connectionFactory.OpenConnectionAsync(cancellationToken);
        var commandText = BuildResetFailedAttemptsCommandText(_options.TableName);
        await using var command = new NpgsqlCommand(commandText, connection);
        command.Parameters.AddWithValue("userId", userId);
        await command.ExecuteNonQueryAsync(cancellationToken);
    }}
}}
"""

    auth_controller_code = f"""using {namespace}.Models;
using {namespace}.Services;
using Microsoft.AspNetCore.Mvc;

namespace {namespace}.Controllers;

[ApiController]
public sealed class AuthController : ControllerBase
{{
    private readonly IAuthenticationService _authenticationService;

    public AuthController(IAuthenticationService authenticationService)
    {{
        _authenticationService = authenticationService;
    }}

    [HttpPost(AuthRoutes.{login_route_name})]
    [ProducesResponseType(typeof(LoginResponse), StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<LoginResponse>> Login([FromBody] LoginRequest request, CancellationToken cancellationToken)
    {{
        try
        {{
            var response = await _authenticationService.LoginAsync(request, cancellationToken);
            return Ok(response);
        }}
        catch (UnauthorizedAccessException)
        {{
            return Unauthorized(new {{ error = "invalid_credentials" }});
        }}
    }}
}}
"""

    health_controller_code = f"""using Microsoft.AspNetCore.Mvc;

namespace {namespace}.Controllers;

[ApiController]
public sealed class HealthController : ControllerBase
{{
    [HttpGet("/health")]
    public IActionResult Health() => Ok(new {{ status = "healthy" }});

    [HttpGet("/ready")]
    public IActionResult Ready() => Ok(new {{ status = "ready" }});
}}
"""

    program_code = f"""using System.Text;
using {namespace}.Data;
using {namespace}.Models;
using {namespace}.Services;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddControllers();
builder.Services.AddEndpointsApiExplorer();

var tokenOptions = new AuthTokenOptions
{{
    Issuer = builder.Configuration["AUTH_TOKEN_ISSUER"] ?? "synthetix-auth",
    Audience = builder.Configuration["AUTH_TOKEN_AUDIENCE"] ?? "modernized-app",
    SigningKey = builder.Configuration["AUTH_TOKEN_SIGNING_KEY"] ?? throw new InvalidOperationException("AUTH_TOKEN_SIGNING_KEY is required."),
    ExpiryMinutes = int.TryParse(builder.Configuration["AUTH_TOKEN_EXPIRY_MINUTES"], out var expiryMinutes) ? expiryMinutes : 30,
}};
if (Encoding.UTF8.GetByteCount(tokenOptions.SigningKey) < 32)
{{
    throw new InvalidOperationException("AUTH_TOKEN_SIGNING_KEY must be at least 32 bytes.");
}}

var lockoutOptions = new AuthLockoutOptions
{{
    FailureThreshold = int.TryParse(builder.Configuration["AUTH_LOCKOUT_THRESHOLD"], out var threshold) ? threshold : 5,
}};

var repoOptions = new PostgresCredentialRepositoryOptions
{{
    TableName = builder.Configuration["AUTH_DB_TABLE"] ?? "user_credentials",
}};

builder.Services.AddSingleton(tokenOptions);
builder.Services.AddSingleton(lockoutOptions);
builder.Services.AddSingleton(repoOptions);
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(options =>
    {{
        options.TokenValidationParameters = new TokenValidationParameters
        {{
            ValidateIssuer = true,
            ValidIssuer = tokenOptions.Issuer,
            ValidateAudience = true,
            ValidAudience = tokenOptions.Audience,
            ValidateIssuerSigningKey = true,
            IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(tokenOptions.SigningKey)),
            ValidateLifetime = true,
            ClockSkew = TimeSpan.FromMinutes(1),
        }};
    }});
builder.Services.AddAuthorization();
builder.Services.AddSingleton<ITokenIssuer, JwtTokenIssuer>();
builder.Services.AddSingleton<IPasswordHashVerifier, PasswordHashVerifier>();
builder.Services.AddScoped<INpgsqlConnectionFactory, NpgsqlConnectionFactory>();
builder.Services.AddScoped<IUserCredentialRepository, PostgresUserCredentialRepository>();
builder.Services.AddScoped<ILoginLockoutPolicy, DatabaseLoginLockoutPolicy>();
builder.Services.AddScoped<IAuthenticationService, CredentialAuthenticationService>();

var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.Run();

public partial class Program;
"""

    main_project_code = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Microsoft.AspNetCore.Authentication.JwtBearer" Version="8.0.8" />
    <PackageReference Include="Npgsql" Version="8.0.3" />
  </ItemGroup>
</Project>
"""

    test_project_code = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <IsPackable>false</IsPackable>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />
    <PackageReference Include="xunit" Version="2.9.0" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2">
      <IncludeAssets>runtime; build; native; contentfiles; analyzers; buildtransitive</IncludeAssets>
      <PrivateAssets>all</PrivateAssets>
    </PackageReference>
  </ItemGroup>

  <ItemGroup>
    <ProjectReference Include="..\\{project_file}" />
  </ItemGroup>
</Project>
"""

    tests_code = f"""using System.IdentityModel.Tokens.Jwt;
using System.Security.Cryptography;
using System.Text;
using {namespace}.Data;
using {namespace}.Models;
using {namespace}.Services;

namespace {namespace}.Tests;

public sealed class LoginParityTests
{{
    [Fact]
    public async Task Login_returns_jwt_and_expires_at_for_valid_credentials()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord());
        var service = BuildService(repository);

        var response = await service.LoginAsync(new LoginRequest("bank-user", "correct-password"), CancellationToken.None);
        var jwt = new JwtSecurityTokenHandler().ReadJwtToken(response.{token_prop});

        Assert.False(string.IsNullOrWhiteSpace(response.{token_prop}));
        Assert.True(response.{expires_prop} > DateTimeOffset.UtcNow);
        Assert.Equal("7", jwt.Subject);
        Assert.Equal("bank-user", jwt.Claims.First(claim => claim.Type == JwtRegisteredClaimNames.UniqueName).Value);
    }}

    [Fact]
    public async Task Login_rejects_invalid_password_and_records_failed_attempt()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord());
        var service = BuildService(repository);

        await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            service.LoginAsync(new LoginRequest("bank-user", "wrong-password"), CancellationToken.None));

        Assert.Equal(1, repository.IncrementFailedAttemptCalls);
        Assert.Equal(0, repository.DeactivateUserCalls);
        Assert.Equal(0, repository.ResetFailedAttemptCalls);
    }}

    [Fact]
    public async Task Login_deactivates_user_when_lockout_threshold_is_reached()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord(failedAttemptCount: 4));
        var service = BuildService(repository);

        await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            service.LoginAsync(new LoginRequest("bank-user", "wrong-password"), CancellationToken.None));

        Assert.Equal(1, repository.IncrementFailedAttemptCalls);
        Assert.Equal(1, repository.DeactivateUserCalls);
    }}

    [Fact]
    public async Task Login_rejects_inactive_user()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord(isActive: false));
        var service = BuildService(repository);

        await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            service.LoginAsync(new LoginRequest("bank-user", "correct-password"), CancellationToken.None));
    }}

    [Fact]
    public async Task Login_rejects_unknown_user()
    {{
        var repository = BuildRepositorySpy(record: null);
        var service = BuildService(repository);

        await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            service.LoginAsync(new LoginRequest("unknown-user", "correct-password"), CancellationToken.None));
    }}

    [Fact]
    public async Task Login_rejects_empty_username_or_password_without_hitting_repository()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord());
        var service = BuildService(repository);

        await Assert.ThrowsAsync<UnauthorizedAccessException>(() =>
            service.LoginAsync(new LoginRequest("", ""), CancellationToken.None));

        Assert.Equal(0, repository.FindByUsernameCalls);
    }}

    [Fact]
    public void PasswordHashVerifier_returns_false_for_malformed_hash()
    {{
        var verifier = new PasswordHashVerifier();

        Assert.False(verifier.Verify("correct-password", "not-a-valid-hash"));
    }}

    [Fact]
    public void Repository_sql_builders_reference_real_table_name()
    {{
        var increment = PostgresUserCredentialRepository.BuildIncrementFailedAttemptsCommandText("user_credentials");
        var deactivate = PostgresUserCredentialRepository.BuildDeactivateUserCommandText("user_credentials");
        var reset = PostgresUserCredentialRepository.BuildResetFailedAttemptsCommandText("user_credentials");

        Assert.Contains("update user_credentials", increment, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("failed_attempt_count", increment, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("returning", increment, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("is_active = false", deactivate, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("failed_attempt_count = 0", reset, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("update 0", increment, StringComparison.OrdinalIgnoreCase);
    }}

    [Fact]
    public void Login_endpoint_route_is_stable()
    {{
        Assert.Equal("{contract_path}", AuthRoutes.{login_route_name});
    }}

    [Fact]
    public async Task Login_preserves_expected_authenticated_session_behavior()
    {{
        var repository = BuildRepositorySpy(record: BuildCredentialRecord());
        var service = BuildService(repository);

        var response = await service.LoginAsync(new LoginRequest("bank-user", "correct-password"), CancellationToken.None);

        Assert.False(string.IsNullOrWhiteSpace(response.{token_prop}));
        Assert.True(response.{expires_prop} > DateTimeOffset.UtcNow);
        Assert.Equal(1, repository.ResetFailedAttemptCalls);
    }}

    private static CredentialAuthenticationService BuildService(RepositorySpy repository)
    {{
        var tokenIssuer = new JwtTokenIssuer(new AuthTokenOptions
        {{
            SigningKey = "integration-test-signing-key-1234567890",
            ExpiryMinutes = 30,
            Issuer = "synthetix-auth",
            Audience = "modernized-app",
        }});
        var verifier = new PasswordHashVerifier();
        var lockoutPolicy = new DatabaseLoginLockoutPolicy(repository, new AuthLockoutOptions {{ FailureThreshold = 5 }});
        return new CredentialAuthenticationService(repository, verifier, tokenIssuer, lockoutPolicy);
    }}

    private static UserCredentialRecord BuildCredentialRecord(bool isActive = true, int failedAttemptCount = 0)
    {{
        return new UserCredentialRecord(7, "bank-user", BuildStoredHash("correct-password"), isActive, failedAttemptCount);
    }}

    private static RepositorySpy BuildRepositorySpy(UserCredentialRecord? record)
    {{
        return new RepositorySpy(record);
    }}

    private static string BuildStoredHash(string password)
    {{
        var salt = Encoding.UTF8.GetBytes("synthetix-auth-salt");
        const int iterations = 100_000;
        var hash = Rfc2898DeriveBytes.Pbkdf2(password, salt, iterations, HashAlgorithmName.SHA256, 32);
        return $"{{iterations}}.{{Convert.ToBase64String(salt)}}.{{Convert.ToBase64String(hash)}}";
    }}

    private sealed class RepositorySpy : IUserCredentialRepository
    {{
        private readonly UserCredentialRecord? _record;

        public RepositorySpy(UserCredentialRecord? record)
        {{
            _record = record;
        }}

        public int FindByUsernameCalls {{ get; private set; }}
        public int IncrementFailedAttemptCalls {{ get; private set; }}
        public int DeactivateUserCalls {{ get; private set; }}
        public int ResetFailedAttemptCalls {{ get; private set; }}

        public Task<UserCredentialRecord?> FindByUsernameAsync(string username, CancellationToken cancellationToken)
        {{
            FindByUsernameCalls += 1;
            return Task.FromResult(_record is not null && _record.Username == username ? _record : null);
        }}

        public Task<int> IncrementFailedAttemptsAsync(int userId, CancellationToken cancellationToken)
        {{
            IncrementFailedAttemptCalls += 1;
            return Task.FromResult((_record?.FailedAttemptCount ?? 0) + 1);
        }}

        public Task DeactivateUserAsync(int userId, CancellationToken cancellationToken)
        {{
            DeactivateUserCalls += 1;
            return Task.CompletedTask;
        }}

        public Task ResetFailedAttemptsAsync(int userId, CancellationToken cancellationToken)
        {{
            ResetFailedAttemptCalls += 1;
            return Task.CompletedTask;
        }}
    }}
}}
"""

    dockerfile_code = f"""FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY . .
RUN dotnet restore "{project_file}"
RUN dotnet publish "{project_file}" -c Release -o /app/publish /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS final
WORKDIR /app
RUN adduser --disabled-password --gecos '' appuser && chown -R appuser /app
ENV ASPNETCORE_URLS=http://0.0.0.0:${{PORT:-8080}}
COPY --from=build /app/publish .
USER appuser
ENTRYPOINT ["dotnet", "{component_name}.dll"]
"""

    dockerignore_code = """**/bin/
**/obj/
**/Tests/
.git/
run_artifacts/
"""

    readme_code = f"""# {component_name}

Deterministic brownfield authentication vertical slice for `{contract_path}`.

## Included behavior
- Implements `{auth_profile["contract_method"]} {contract_path}`
- Verifies credentials against PostgreSQL-backed credential data
- Issues JWT access tokens with `sub`, `unique_name`, `iss`, `aud`, and `exp` claims
- Applies a configurable lockout threshold on repeated password failures
- Preserves the scoped parity assertion: {expected_output}

## Environment variables
- `PORT`
- `AUTH_DB_CONNECTION_STRING`
- `AUTH_DB_TABLE` (optional, defaults to `user_credentials`)
- `AUTH_TOKEN_SIGNING_KEY` (minimum 32 bytes)
- `AUTH_TOKEN_ISSUER` (optional)
- `AUTH_TOKEN_AUDIENCE` (optional)
- `AUTH_TOKEN_EXPIRY_MINUTES` (optional)
- `AUTH_LOCKOUT_THRESHOLD` (optional)

## Run
```bash
dotnet restore
dotnet build
dotnet test Tests/{component_name}.Tests.csproj
PORT=8080 AUTH_DB_CONNECTION_STRING=\"Host=localhost;Database=bank;Username=app;Password=secret\" AUTH_TOKEN_SIGNING_KEY=\"a-very-long-signing-key-at-least-32chars\" dotnet run --project {project_file}
```
"""

    files = [
        ("Program.cs", "Application entrypoint and dependency registration.", program_code),
        (project_file, "ASP.NET Core 8 project definition.", main_project_code),
        ("Controllers/AuthController.cs", "Authentication API controller.", auth_controller_code),
        ("Controllers/HealthController.cs", "Health and readiness endpoints.", health_controller_code),
        ("Models/LoginContracts.cs", "Authentication routes, DTOs, token options, and lockout options.", models_code),
        ("Services/IAuthenticationService.cs", "Authentication service contract.", service_contract_code),
        ("Services/CredentialAuthenticationService.cs", "Contract-aligned login flow implementation.", auth_service_code),
        ("Services/JwtTokenIssuer.cs", "JWT token issuance aligned to the approved auth model.", token_issuer_code),
        ("Services/PasswordHashVerifier.cs", "PBKDF2 password hash verification.", hash_verifier_code),
        ("Services/ILoginLockoutPolicy.cs", "Lockout policy contract for failed login attempts.", lockout_contract_code),
        ("Services/DatabaseLoginLockoutPolicy.cs", "Database-backed lockout policy implementation.", lockout_impl_code),
        ("Data/IUserCredentialRepository.cs", "Credential repository abstraction.", repository_contract_code),
        ("Data/PostgresCredentialRepositoryOptions.cs", "Typed repository options for table resolution.", repository_options_code),
        ("Data/PostgresUserCredentialRepository.cs", "PostgreSQL credential lookup and lockout updates.", repository_impl_code),
        ("Data/NpgsqlConnectionFactory.cs", "Managed PostgreSQL connection factory.", connection_factory_code),
        (test_project_file, "xUnit test project for auth parity coverage.", test_project_code),
        ("Tests/LoginParityTests.cs", "Regression-oriented login parity tests.", tests_code),
        ("Dockerfile", "Container build for the authentication service.", dockerfile_code),
        (".dockerignore", "Docker build context exclusions.", dockerignore_code),
        ("README.md", "Build and run instructions for the component.", readme_code),
    ]

    artifact_files = [
        {
            "path": path,
            "description": description,
            "code": code,
            "lines_of_code": _loc(code),
        }
        for path, description, code in files
    ]
    total_loc = sum(item["lines_of_code"] for item in artifact_files)

    return {
        "component_name": component_name,
        "language": "C#",
        "framework": "ASP.NET Core 8",
        "files": artifact_files,
        "dependencies": [
            "Microsoft.AspNetCore.Authentication.JwtBearer@8.0.8",
            "Npgsql@8.0.3",
            "Microsoft.NET.Test.Sdk@17.11.1",
            "xunit@2.9.0",
            "xunit.runner.visualstudio@2.8.2",
        ],
        "environment_variables": [
            "PORT",
            "AUTH_DB_CONNECTION_STRING",
            "AUTH_DB_TABLE",
            "AUTH_TOKEN_SIGNING_KEY",
            "AUTH_TOKEN_ISSUER",
            "AUTH_TOKEN_AUDIENCE",
            "AUTH_TOKEN_EXPIRY_MINUTES",
            "AUTH_LOCKOUT_THRESHOLD",
        ],
        "docker_support": True,
        "total_loc": total_loc,
        "notes": "Deterministic authentication vertical slice with JWT, lockout handling, typed repository options, and denial-path coverage.",
    }


def _json_literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, indent=2)


def _screen_class_name(screen_id: str) -> str:
    return _pascal_identifier(screen_id)


def _relative_route(route: str) -> str:
    stripped = str(route or "").strip().strip("/")
    return "/" + stripped if stripped else "/"


def _humanize_identifier(value: str) -> str:
    original = str(value or "").strip()
    text = original
    if not text:
        return ""
    text = re.sub(r"^(label|frame|txt|lbl|cmd|btn|cbo|cmb|dtp|grd|opt|chk|frm|fra|mnu|lst|rdo)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[_-]+", " ", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"\s+", " ", text).strip()
    if text and " " not in text and text.islower():
        text = " ".join(_split_compound_identifier(text))
    if text.isdigit():
        lowered = original.lower()
        if lowered.startswith(("lbl", "label")):
            return f"Label {text}"
        if lowered.startswith(("frame", "fra")):
            return f"Group {text}"
    words = []
    for part in text.split():
        if part.lower() == "id":
            words.append("ID")
        else:
            words.append(part.title())
    return " ".join(words)


def _split_compound_identifier(value: str) -> list[str]:
    text = str(value or "").strip().lower()
    if not text:
        return []
    lexicon = [
        "transaction",
        "customer",
        "account",
        "balance",
        "cheque",
        "issued",
        "search",
        "interest",
        "monthly",
        "details",
        "reports",
        "statement",
        "within",
        "between",
        "payment",
        "mode",
        "first",
        "last",
        "type",
        "date",
        "from",
        "to",
        "bank",
        "name",
        "field",
        "label",
        "give",
        "view",
        "add",
        "sex",
        "cash",
        "yes",
        "no",
        "ext",
        "group",
        "of",
        "id",
    ]
    words: list[str] = []
    remaining = text
    while remaining:
        match = next((token for token in lexicon if remaining.startswith(token)), "")
        if match:
            words.append(match)
            remaining = remaining[len(match):]
            continue
        if len(remaining) <= 3:
            words.append(remaining)
            break
        words.append(remaining[:1])
        remaining = remaining[1:]
    merged: list[str] = []
    for word in words:
        if merged and len(word) == 1 and len(merged[-1]) <= 2:
            merged[-1] = merged[-1] + word
        else:
            merged.append(word)
    return merged


def _screen_field_display_label(field: dict[str, Any]) -> str:
    label = str(field.get("label", "")).strip()
    raw_id = str(field.get("id", "")).strip()
    cleaned_label = _humanize_identifier(label)
    if label and _normalize_text(cleaned_label or label) not in {"", _normalize_text(raw_id)} and not raw_id.lower().startswith("txt"):
        return cleaned_label or label
    if label and not _normalize_text(raw_id).startswith("label"):
        candidate = _humanize_identifier(label)
        if candidate:
            return candidate
    if raw_id:
        candidate = _humanize_identifier(raw_id)
        if candidate:
            return candidate
    if cleaned_label:
        return cleaned_label
    if label:
        return label
    binding = _as_dict(field.get("binding"))
    binding_name = str(binding.get("api_field", "")).strip() or str(binding.get("path", "")).strip()
    if binding_name:
        return _humanize_identifier(binding_name) or label or _humanize_identifier(raw_id) or "Field"
    return _humanize_identifier(raw_id) or label or "Field"


def _screen_field_is_generic_legacy_label(field: dict[str, Any]) -> bool:
    if _screen_field_semantic_kind(field) != "display":
        return False
    raw_id = str(field.get("id", "")).strip().lower()
    label = _screen_field_display_label(field).strip()
    normalized_label = _normalize_text(label)
    if raw_id.startswith(("lbl", "label")) and re.fullmatch(r"(lbl|label)\d+", raw_id):
        return True
    return normalized_label in {"fieldlabel", "labelfield", "label", "label1", "label2", "label3"}


def _screen_field_is_generic_legacy_frame(field: dict[str, Any]) -> bool:
    if _screen_field_semantic_kind(field) != "fieldset":
        return False
    raw_id = str(field.get("id", "")).strip().lower()
    label = _screen_field_display_label(field).strip()
    return bool(re.fullmatch(r"(frame|fra)\d+", raw_id) or re.fullmatch(r"Group \d+", label, flags=re.IGNORECASE))


def _screen_field_should_render(field: dict[str, Any]) -> bool:
    return not (
        _screen_field_is_generic_legacy_label(field)
        or _screen_field_is_generic_legacy_frame(field)
    )


def _screen_field_is_redundant_partial_display(
    field: dict[str, Any],
    all_fields: list[dict[str, Any]],
) -> bool:
    if _screen_field_semantic_kind(field) != "display":
        return False
    label = _normalize_text(_screen_field_display_label(field))
    if label not in {"first", "last"}:
        return False
    expanded = f"{label}name"
    return any(
        candidate is not field
        and _screen_field_semantic_kind(candidate) == "display"
        and _normalize_text(_screen_field_display_label(candidate)) == expanded
        for candidate in all_fields
        if isinstance(candidate, dict)
    )


def _screen_visible_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = [
        field for field in fields
        if isinstance(field, dict) and _screen_field_should_render(field)
    ]
    return [
        field for field in candidates
        if not _screen_field_is_redundant_partial_display(field, candidates)
    ]


def _screen_field_semantic_kind(field: dict[str, Any]) -> str:
    field_id = str(field.get("id", "")).strip().lower()
    control_type = str(field.get("control_type", "")).strip().lower()
    data_type = str(field.get("data_type", "")).strip().lower()
    if field_id.startswith(("frame", "fra")) or control_type in {"fieldset", "frame", "group", "container"}:
        return "fieldset"
    if field_id.startswith("mnu") or control_type == "nav":
        return "nav"
    if field_id.startswith(("lbl", "label")) or control_type in {"output", "label", "display"}:
        return "display"
    if field_id.startswith(("opt", "rdo")) or control_type == "radio":
        return "radio"
    if field_id.startswith(("cbo", "cmb", "lst")) or control_type == "select":
        return "select"
    if field_id.startswith("chk") or control_type in {"checkbox", "toggle"} or data_type == "boolean":
        return "checkbox"
    if control_type in {"textarea", "multiline"}:
        return "textarea"
    return "input"


def _screen_field_submittable(field: dict[str, Any]) -> bool:
    return _screen_field_semantic_kind(field) in {"input", "textarea", "checkbox", "radio", "select"}


def _screen_field_option_values(field: dict[str, Any]) -> list[str]:
    field_id = str(field.get("id", "")).strip().lower()
    label = _screen_field_display_label(field).lower()
    if field_id.endswith(("yes", "no")):
        return ["Yes", "No"]
    if field_id.endswith(("cash", "cheque", "check")):
        return ["Cash", "Cheque"]
    if field_id.endswith(("major", "minor")):
        return ["Major", "Minor"]
    if "sex" in field_id or "gender" in field_id or "sex" in label or "gender" in label:
        return ["Male", "Female", "Other"]
    if "relationship" in field_id or "relationship" in label:
        return ["Self", "Spouse", "Parent", "Guardian", "Nominee"]
    if "type" in field_id or "account" in label:
        return ["Savings", "Current", "Fixed Deposit"]
    return ["Select an option"]


def _screen_field_radio_group(field: dict[str, Any]) -> str:
    field_id = str(field.get("id", "")).strip().lower()
    if field_id.endswith(("yes", "no")):
        return "yesno"
    if field_id.endswith(("cash", "cheque", "check")):
        return "paymentmode"
    if field_id.endswith(("major", "minor")):
        return "majorminor"
    return re.sub(r"(yes|no|cash|cheque|check|major|minor)$", "", field_id) or field_id


def _screen_field_radio_group_label(field: dict[str, Any]) -> str:
    group = _screen_field_radio_group(field)
    group_labels = {
        "yesno": "Yes Or No",
        "paymentmode": "Payment Mode",
        "majorminor": "Major Or Minor",
    }
    return group_labels.get(group, _humanize_identifier(group) or _screen_field_display_label(field))


def _screen_field_radio_option_value(field: dict[str, Any]) -> str:
    field_id = str(field.get("id", "")).strip().lower()
    if field_id.endswith("yes"):
        return "Yes"
    if field_id.endswith("no"):
        return "No"
    if field_id.endswith("cash"):
        return "Cash"
    if field_id.endswith(("cheque", "check")):
        return "Cheque"
    if field_id.endswith("major"):
        return "Major"
    if field_id.endswith("minor"):
        return "Minor"
    return _screen_field_display_label(field)


def _screen_field_navigation_target(
    field: dict[str, Any],
    *,
    package: dict[str, Any],
    route_lookup: dict[str, str],
) -> str:
    field_id = str(field.get("id", "")).strip().lower()
    if any(token in field_id for token in ("exit", "close")):
        return "/"
    heuristic_map = {
        "deposit": "/ui/frmdeposit",
        "withdraw": "/ui/frmwithdraw",
        "customer": "/ui/frmcustomer",
        "report": "/ui/reports",
        "setting": "/ui/frmsettings",
        "interest": "/ui/addinterest",
        "between": "/ui/frmwithindate",
        "transaction": "/ui/frmdeposit",
    }
    for screen_id, route in route_lookup.items():
        normalized_screen = _normalize_text(screen_id)
        if normalized_screen and normalized_screen in _normalize_text(field_id):
            return route
    for token, route in heuristic_map.items():
        if token in field_id:
            return route
    opens = _as_list(_as_dict(package.get("navigation_map")).get("opens"))
    for row in opens:
        if not isinstance(row, dict):
            continue
        route = str(row.get("route", "")).strip()
        if route:
            return route
    return "#"


def _screen_field_required(field: dict[str, Any]) -> bool:
    if bool(field.get("required")):
        return True
    for rule in _as_list(field.get("validation")):
        if isinstance(rule, dict) and str(rule.get("kind", "")).strip().lower() == "required":
            return True
    return False


def _screen_field_max_length(field: dict[str, Any]) -> int | None:
    for rule in _as_list(field.get("validation")):
        if not isinstance(rule, dict):
            continue
        if str(rule.get("kind", "")).strip().lower() != "max_length":
            continue
        params = _as_dict(rule.get("parameters"))
        try:
            return int(params.get("max"))
        except (TypeError, ValueError):
            return None
    return None


def _screen_field_numeric(field: dict[str, Any]) -> bool:
    data_type = str(field.get("data_type", "")).strip().lower()
    if data_type in {"numeric", "number", "integer", "decimal", "currency", "amount", "identifier"}:
        return True
    for rule in _as_list(field.get("validation")):
        if isinstance(rule, dict) and str(rule.get("kind", "")).strip().lower() == "numeric":
            return True
    return False


def _screen_field_render_kind(field: dict[str, Any]) -> str:
    return _screen_field_semantic_kind(field)


def _screen_field_input_type(field: dict[str, Any]) -> str:
    field_id = str(field.get("id", "")).strip().lower()
    label = str(field.get("label", "")).strip().lower()
    data_type = str(field.get("data_type", "")).strip().lower()
    render_kind = _screen_field_render_kind(field)
    if render_kind not in {"input", "textarea"}:
        return "text"
    if "password" in field_id or "password" in label or field_id.endswith("pass"):
        return "password"
    if "date" in field_id or "date" in label:
        return "date"
    if data_type in {"email"} or "email" in field_id:
        return "email"
    if data_type in {"currency", "number", "integer", "identifier"}:
        return "number"
    return "text"


def _screen_field_input_mode(field: dict[str, Any]) -> str:
    if _screen_field_numeric(field):
        return "numeric"
    if _screen_field_input_type(field) == "email":
        return "email"
    return "text"


def _screen_field_placeholder(field: dict[str, Any]) -> str:
    placeholder = str(field.get("placeholder", "")).strip()
    if placeholder:
        return placeholder
    label = _screen_field_display_label(field)
    semantic_kind = _screen_field_semantic_kind(field)
    if semantic_kind in {"display", "fieldset", "nav"}:
        return ""
    if _screen_field_required(field):
        return f"Enter {label.lower()}"
    return f"Optional {label.lower()}"


def _screen_field_help_text(field: dict[str, Any]) -> str:
    semantic_kind = _screen_field_semantic_kind(field)
    if semantic_kind in {"display", "fieldset", "nav"}:
        return ""
    validation = _as_list(field.get("validation"))
    messages = [
        _screen_validation_message(field, rule, use_hint=True)
        for rule in validation
        if isinstance(rule, dict)
    ]
    messages = [message for message in messages if message]
    max_length = _screen_field_max_length(field)
    if messages:
        return messages[0]
    if max_length:
        return f"Maximum length: {max_length} characters."
    if _screen_field_numeric(field):
        return "Enter digits only."
    return ""


def _screen_validation_message(
    field: dict[str, Any],
    rule: dict[str, Any],
    *,
    use_hint: bool = False,
) -> str:
    label = _screen_field_display_label(field)
    kind = str(rule.get("kind", "")).strip().lower()
    raw_message = str(rule.get("message", "")).strip()
    normalized_raw = _normalize_text(raw_message)
    normalized_label = _normalize_text(label)

    if kind == "required":
        if use_hint:
            return ""
        return f"{label} is required."
    if kind == "numeric":
        if use_hint:
            return "Enter digits only."
        return f"{label} must be numeric."
    if kind == "max_length":
        params = _as_dict(rule.get("parameters"))
        try:
            max_length = int(params.get("max"))
        except (TypeError, ValueError):
            max_length = None
        if max_length:
            return f"{label} must be {max_length} characters or fewer."

    if raw_message and normalized_label and normalized_label not in normalized_raw:
        for prefix in ("txt", "lbl", "cbo", "cmb", "dtp", "opt", "chk", "mnu", "fra", "frame"):
            if normalized_raw.startswith(prefix):
                replacement = raw_message
                replacement = re.sub(rf"^{prefix}", "", replacement, flags=re.IGNORECASE)
                replacement = _humanize_identifier(replacement)
                if replacement:
                    return replacement
    return raw_message


def _screen_event_navigation_target(event: dict[str, Any], route: str) -> str:
    for step in _as_list(event.get("steps")):
        if not isinstance(step, dict):
            continue
        if str(step.get("kind", "")).strip().lower() != "navigate":
            continue
        target = str(step.get("target", "")).strip()
        if not target:
            continue
        if target.lower() in {"previous", "list"}:
            return "/"
        return target if target.startswith("/") else route
    return ""


def _screen_event_success_message(event: dict[str, Any]) -> str:
    for row in _as_list(event.get("success_messages")):
        if isinstance(row, dict) and str(row.get("text", "")).strip():
            return str(row.get("text", "")).strip()
    name = str(event.get("name", "")).strip() or "Screen action"
    return f"{name} completed successfully."


def _screen_event_target_hint(event: dict[str, Any], route: str) -> str:
    targets = [
        str(step.get("target", "")).strip()
        for step in _as_list(event.get("steps"))
        if isinstance(step, dict) and str(step.get("target", "")).strip()
    ]
    if targets:
        return ", ".join(targets[:2])
    navigation_target = _screen_event_navigation_target(event, route)
    if navigation_target:
        return navigation_target
    return "No downstream targets"


def _build_validation_lines(validation_rows: list[dict[str, Any]], fields_by_id: dict[str, dict[str, Any]]) -> str:
    lines: list[str] = []
    for row in validation_rows:
        if not isinstance(row, dict):
            continue
        field_id = str(row.get("field_id", "")).strip()
        rule_ids = [str(rule_id).strip() for rule_id in _as_list(row.get("rule_ids")) if str(rule_id).strip()]
        if not field_id:
            continue
        field = fields_by_id.get(field_id, {})
        if field and not _screen_field_submittable(field):
            continue
        if any("required" in rule_id.lower() for rule_id in rule_ids):
            display_field = field or {"id": field_id}
            lines.append(
                f"""        if (!Request.HasFormContentType || string.IsNullOrWhiteSpace(Request.Form["{field_id}"]))
        {{
            Errors["{field_id}"] = "{_escape_csharp_string(_screen_validation_message(display_field, {'kind': 'required'}))}";
        }}"""
            )
    return "\n".join(lines) if lines else "        // No contract validation rules were provided."


def _scaffold_api_targets_by_event(package: dict[str, Any]) -> dict[str, list[str]]:
    results: dict[str, list[str]] = {}
    for row in _as_list(package.get("api_binding_map")):
        if not isinstance(row, dict):
            continue
        event_id = str(row.get("event_id", "")).strip()
        targets = [str(target).strip() for target in _as_list(row.get("targets")) if str(target).strip()]
        if event_id and targets:
            results[event_id] = targets
    return results


def _render_scaffold_field_markup(
    field: dict[str, Any],
    *,
    package: dict[str, Any],
    route_lookup: dict[str, str],
) -> str:
    if not _screen_field_should_render(field):
        return ""
    field_id = str(field.get("id", "")).strip()
    label = _screen_field_display_label(field)
    help_text = _screen_field_help_text(field)
    semantic_kind = _screen_field_semantic_kind(field)
    if not field_id:
        return ""
    if semantic_kind == "fieldset":
        return f"""        <fieldset class="ui-scaffold-group" data-field-id="{field_id}">
            <legend>{label}</legend>
        </fieldset>"""
    if semantic_kind == "display":
        return f"""        <div class="ui-scaffold-field ui-scaffold-display" data-field-id="{field_id}">
            <label for="{field_id}">{label}</label>
            <output id="{field_id}" aria-live="polite">@Model.DisplayValues.GetValueOrDefault("{field_id}", "—")</output>
        </div>"""
    if semantic_kind == "nav":
        href = _screen_field_navigation_target(field, package=package, route_lookup=route_lookup)
        return f"""        <div class="ui-scaffold-nav-item" data-field-id="{field_id}">
            <a class="ui-scaffold-nav-link" href="{href}">{label}</a>
        </div>"""
    if semantic_kind == "radio":
        return ""
    if semantic_kind == "select":
        options_markup = "\n".join(
            f'                <option value="{_escape_html_attribute(option)}">{option}</option>'
            for option in _screen_field_option_values(field)
        )
        return f"""        <div class="ui-scaffold-field" data-field-id="{field_id}">
            <label for="{field_id}">{label}</label>
            <select id="{field_id}" name="{field_id}">
{options_markup}
            </select>
            {f'<p class="ui-scaffold-hint">{help_text}</p>' if help_text else ''}
        </div>"""
    if semantic_kind == "checkbox":
        return f"""        <div class="ui-scaffold-field ui-scaffold-checkbox" data-field-id="{field_id}">
            <label>
                <input type="checkbox" id="{field_id}" name="{field_id}" />
                <span>{label}</span>
            </label>
        </div>"""
    input_type = _screen_field_input_type(field)
    placeholder = _escape_html_attribute(_screen_field_placeholder(field))
    return f"""        <div class="ui-scaffold-field" data-field-id="{field_id}">
        <label for="{field_id}">{label}</label>
        <input type="{input_type}" id="{field_id}" name="{field_id}" placeholder="{placeholder}" value="@Model.State.GetValueOrDefault("{field_id}", string.Empty)" />
            @if (Model.Errors.ContainsKey("{field_id}"))
            {{
                <span data-error-for="{field_id}">@Model.Errors["{field_id}"]</span>
            }}
            {f'<p class="ui-scaffold-hint">{help_text}</p>' if help_text else ''}
        </div>"""


def _render_scaffold_radio_group_markup(fields: list[dict[str, Any]]) -> str:
    grouped_fields = [field for field in fields if _screen_field_semantic_kind(field) == "radio"]
    if not grouped_fields:
        return ""
    first = grouped_fields[0]
    group_name = _escape_html_attribute(_screen_field_radio_group(first))
    group_label = _screen_field_radio_group_label(first)
    options_markup = "\n".join(
        f"""            <label class="ui-scaffold-choice-option">
                <input type="radio" id="{_escape_html_attribute(str(field.get('id', '')).strip())}" name="{group_name}" value="{_escape_html_attribute(_screen_field_radio_option_value(field))}" />
                <span>{_screen_field_radio_option_value(field)}</span>
            </label>"""
        for field in grouped_fields
    )
    return f"""        <fieldset class="ui-scaffold-choice" data-radio-group="{group_name}">
            <legend>{group_label}</legend>
{options_markup}
        </fieldset>"""


def _escape_html_attribute(value: str) -> str:
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _build_csharp_screen_scaffold_slice(
    component: dict[str, Any],
    handoff: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    component_name = str(profile.get("component_name") or component.get("name") or handoff.get("component_name") or "UiScaffold").strip()
    render_profile = load_default_render_profile()
    style_asset_name, style_asset_code = _ui_style_asset()
    screens = profile.get("screens", []) if isinstance(profile.get("screens", []), list) else []
    project_file = f"{component_name}.csproj"
    test_project_file = f"Tests/{component_name}.Tests.csproj"

    package_rows: list[dict[str, Any]] = []
    page_file_rows: list[tuple[str, str, str]] = []
    registry_rows: list[str] = []
    route_rows: list[str] = []
    test_assertions: list[str] = []
    index_cards: list[str] = []
    route_lookup = {
        str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip(): _relative_route(
            str(_as_dict(_as_dict(item.get("ui_scaffold_contract"))).get("route", "")).strip()
            or str(_as_dict(_as_dict(item.get("screen_contract")).get("navigation")).get("default_route", "")).strip()
            or "/"
        )
        for item in screens
        if isinstance(item, dict) and str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip()
    }

    for row in screens:
        if not isinstance(row, dict):
            continue
        screen_contract = row.get("screen_contract", {})
        ui_scaffold_contract = row.get("ui_scaffold_contract", {})
        if not isinstance(screen_contract, dict) or not isinstance(ui_scaffold_contract, dict):
            continue
        package = build_ui_scaffold_package(screen_contract, ui_scaffold_contract)
        package_rows.append(package)

        screen_id = str(screen_contract.get("screen_id", "")).strip() or "screen"
        screen_name = str(screen_contract.get("screen_name", "")).strip() or _screen_class_name(screen_id)
        class_name = _screen_class_name(screen_id)
        route = _relative_route(package.get("route", "/"))
        target_view_path = str(package.get("target_view_path", "")).strip()
        page_model_path = f"{target_view_path}.cs"
        package_path = f"Scaffolds/{screen_id}.ui_scaffold_package.json"
        source_typos = [str(item).strip() for item in _as_list(row.get("source_typos")) if str(item).strip()]

        field_rows = [field for field in _as_list(screen_contract.get("fields")) if isinstance(field, dict)]
        visible_field_rows = _screen_visible_fields(field_rows)
        fields_by_id = {
            str(field.get("id", "")).strip(): field
            for field in field_rows
            if str(field.get("id", "")).strip()
        }
        validation_rows = package.get("validation_map", [])
        event_rows = []
        event_ids: list[str] = []
        event_map: dict[str, dict[str, Any]] = {}
        for event in screen_contract.get("events", []):
            if not isinstance(event, dict):
                continue
            event_id = str(event.get("id", "")).strip()
            if event_id:
                event_ids.append(event_id)
                event_map[event_id] = event
            event_rows.append(
                {
                    "id": event_id,
                    "name": str(event.get("name", "")).strip(),
                    "trigger": _as_dict(event.get("trigger")).get("event_type", ""),
                    "targets": [
                        str(step.get("target", "")).strip()
                        for step in _as_list(event.get("steps"))
                        if isinstance(step, dict) and str(step.get("target", "")).strip()
                    ],
                }
            )

        descriptor_var = f"{class_name}DescriptorJson"
        registry_rows.append(
            f"""    public const string {descriptor_var} = @\"{_json_literal({
        "screen_id": screen_id,
        "screen_name": screen_name,
        "route": route,
        "state_model": package.get("state_model", {}),
        "validation_map": validation_rows,
        "event_wiring": event_rows,
        "navigation_map": package.get("navigation_map", {}),
        "api_binding_map": package.get("api_binding_map", []),
        "accessibility_hooks": package.get("accessibility_hooks", {}),
        "annotations": package.get("annotations", []),
    }).replace('"', '""')}\";"""
        )
        route_rows.append(f'            ["/{screen_id.lower()}"] = "{route}",')
        test_assertions.extend(
            [
                f'        Assert.Contains("{screen_id}", UiScaffoldRegistry.{descriptor_var});',
                f'        Assert.Contains("UI_SCAFFOLD", UiScaffoldRegistry.{descriptor_var});',
                f'        Assert.Contains("{route}", UiScaffoldRegistry.RouteMap["/{screen_id.lower()}"]);',
            ]
        )
        for binding in package.get("api_binding_map", []):
            if not isinstance(binding, dict):
                continue
            for target in binding.get("targets", []):
                target_text = str(target).strip()
                if target_text:
                    test_assertions.append(f'        Assert.Contains("{target_text}", UiScaffoldRegistry.{descriptor_var});')
        rendered_radio_groups: set[str] = set()
        rendered_field_markup: list[str] = []
        for field in visible_field_rows:
            semantic_kind = _screen_field_semantic_kind(field)
            if semantic_kind == "radio":
                group_name = _screen_field_radio_group(field)
                if group_name in rendered_radio_groups:
                    continue
                rendered_radio_groups.add(group_name)
                grouped_fields = [
                    candidate
                    for candidate in visible_field_rows
                    if _screen_field_semantic_kind(candidate) == "radio"
                    and _screen_field_radio_group(candidate) == group_name
                ]
                rendered_field_markup.append(_render_scaffold_radio_group_markup(grouped_fields))
                continue
            rendered_field_markup.append(
                _render_scaffold_field_markup(field, package=package, route_lookup=route_lookup)
            )
        field_markup = "\n".join(markup for markup in rendered_field_markup if markup) or "        <p>No fields defined in the Screen Contract.</p>"

        action_buttons = "\n".join(
            [
                f'        <button class="action-button action-button-{"primary" if str(action.get("kind", "")).strip().lower() == "primary" else "secondary"}" type="submit" formaction="?handler={_pascal_identifier(str(action.get("event_id", "")).strip() or "Action")}"><span>{str(action.get("label", "")).strip()}</span><small>{_screen_event_target_hint(event_map.get(str(action.get("event_id", "")).strip(), {}), route)}</small></button>'
                for action in _as_list(_as_dict(screen_contract.get("structure")).get("actions"))
                if isinstance(action, dict)
            ]
        ) or "        <button class=\"action-button action-button-secondary\" type=\"submit\"><span>Continue</span><small>No downstream targets</small></button>"
        display_field_literals = ", ".join(
            f'"{field_id}"'
            for field_id, field in fields_by_id.items()
            if _screen_field_semantic_kind(field) == "display"
        )
        source_typo_banner = (
            f"<aside class=\"ui-scaffold-warning\">SOURCE_TYPO_PRESERVED: {', '.join(source_typos)}</aside>\n"
            if len(source_typos) > 1
            else ""
        )
        api_targets_by_event = _scaffold_api_targets_by_event(package)
        event_methods = "\n".join(
            f'    public IActionResult OnPost{_pascal_identifier(event_id)}() => HandleEvent("{event_id}");'
            for event_id in event_ids
        ) or '    public IActionResult OnPost() => Page();'
        event_switch_rows = []
        for event_id in event_ids:
            targets = api_targets_by_event.get(event_id, [])
            navigation_target = next(
                (
                    _screen_event_navigation_target(event, route)
                    for event in _as_list(screen_contract.get("events"))
                    if isinstance(event, dict) and str(event.get("id", "")).strip() == event_id
                ),
                "",
            )
            switch_lines = [
                f'                State["lastTriggeredEvent"] = "{event_id}";',
            ]
            for target in targets:
                switch_lines.extend(
                    [
                        f'                State["lastApiTarget"] = "{_escape_csharp_string(target)}";',
                        f'                // TODO: Inject IHttpClientFactory and call {_escape_csharp_string(target)} using the Screen Contract request bindings.',
                    ]
                )
            if navigation_target:
                switch_lines.append(f'                State["lastNavigationTarget"] = "{_escape_csharp_string(navigation_target)}";')
            switch_lines.append("                break;")
            event_switch_rows.append(
                f"""            case "{event_id}":
{chr(10).join(switch_lines)}"""
            )
        event_switch_block = "\n".join(event_switch_rows) if event_switch_rows else ""

        index_code = f"""@page "{route}"
@model {component_name}.Pages.{class_name}.IndexModel
@{{
    ViewData["Title"] = "{screen_name}";
}}
<!-- UI_SCAFFOLD: Visual design intentionally out of scope. -->
<head>
    <link rel="stylesheet" href="/css/{style_asset_name}" />
</head>
<main class="screen-shell" aria-label="{screen_name}">
    <header class="screen-header">
        <p class="meta-chip">Contract: {screen_id}</p>
        <h1>{screen_name}</h1>
        <p>Behavioral scaffold derived from Screen Contract <code>{screen_id}</code>.</p>
    </header>
    {source_typo_banner.rstrip()}
    <form method="post">
{field_markup}
        <nav class="action-bar" aria-label="Screen actions">
{action_buttons}
        </nav>
    </form>
</main>
"""

        page_model_code = f"""using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;

namespace {component_name}.Pages.{class_name};

public sealed class IndexModel : PageModel
{{
    public Dictionary<string, string> State {{ get; }} = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, string> Errors {{ get; }} = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, string> DisplayValues {{ get; }} = new(StringComparer.OrdinalIgnoreCase);

    public void OnGet()
    {{
        State["screenId"] = "{screen_id}";
        foreach (var fieldId in new[] {{ {display_field_literals} }})
        {{
            DisplayValues[fieldId] = string.Empty;
        }}
    }}

    private IActionResult HandleEvent(string eventId)
    {{
        Errors.Clear();
{_build_validation_lines(validation_rows, fields_by_id)}
        if (Errors.Count > 0)
        {{
            return Page();
        }}
        switch (eventId)
        {{
{event_switch_block}
            default:
                State["lastTriggeredEvent"] = eventId;
                break;
        }}
        return Page();
    }}

{event_methods}
}}
"""
        page_file_rows.extend(
            [
                (target_view_path, f"Razor page scaffold for {screen_name}.", index_code),
                (page_model_path, f"PageModel scaffold for {screen_name}.", page_model_code),
                (package_path, f"Serialized UI scaffold package for {screen_name}.", _json_literal(package)),
            ]
        )
        index_cards.append(
            f"""        <article class="screen-card">
            <h2><a href="{route}">{screen_name}</a></h2>
            <p>Structural UI scaffold generated from Screen Contract <code>{screen_id}</code>.</p>
        </article>"""
        )

    program_code = f"""using {component_name}.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddRazorPages();
builder.Services.AddControllers();

var app = builder.Build();

app.UseStaticFiles();
app.MapGet("/health", () => Results.Json(new {{ status = "healthy" }}));
app.MapGet("/ready", () => Results.Json(new {{ status = "ready" }}));
app.MapRazorPages();
app.MapControllers();

app.Run();
"""

    main_project_code = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <Compile Remove="Tests/**/*.cs" />
    <Content Remove="Tests/**/*.cs" />
    <None Remove="Tests/**/*.cs" />
  </ItemGroup>
</Project>
"""

    view_imports_code = """@using Microsoft.AspNetCore.Mvc.RazorPages
@addTagHelper *, Microsoft.AspNetCore.Mvc.TagHelpers
"""

    view_start_code = """@{
    Layout = null;
}
"""

    index_page_code = f"""@page "/"
@model dynamic
<head>
    <link rel="stylesheet" href="/css/{style_asset_name}" />
</head>
<main class="landing-shell">
    <h1>{component_name} UI Scaffold</h1>
    <p>Structural scaffold generated from Screen Contracts.</p>
    <section class="screen-grid">
{chr(10).join(index_cards) if index_cards else '        <article class="screen-card"><p>No screens available.</p></article>'}
    </section>
</main>
"""

    registry_code = f"""namespace {component_name}.Services;

public static class UiScaffoldRegistry
{{
{chr(10).join(registry_rows)}

    public static readonly Dictionary<string, string> RouteMap = new(StringComparer.OrdinalIgnoreCase)
    {{
{chr(10).join(route_rows)}
    }};
}}
"""

    health_controller_code = f"""using Microsoft.AspNetCore.Mvc;

namespace {component_name}.Controllers;

[ApiController]
public sealed class HealthController : ControllerBase
{{
    [HttpGet("/health")]
    public IActionResult Health() => Ok(new {{ status = "healthy" }});

    [HttpGet("/ready")]
    public IActionResult Ready() => Ok(new {{ status = "ready" }});
}}
"""

    scaffold_models_code = f"""namespace {component_name}.Models;

public sealed record UiValidationRule(string FieldId, IReadOnlyList<string> RuleIds);
public sealed record UiEventBinding(string EventId, string Trigger, int StepCount);
"""

    test_project_code = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <IsPackable>false</IsPackable>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../{project_file}" />
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />
    <PackageReference Include="xunit" Version="2.9.0" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2" />
  </ItemGroup>
</Project>
"""

    tests_code = f"""using {component_name}.Services;
using Xunit;

namespace {component_name}.Tests;

public sealed class UiContractConformanceTests
{{
    [Fact]
    public void Screen_contract_descriptors_include_ui_scaffold_annotations()
    {{
{chr(10).join(test_assertions) if test_assertions else '        Assert.NotNull(UiScaffoldRegistry.RouteMap);'}
    }}
}}
"""

    dockerfile_code = f"""FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY . .
RUN dotnet restore "{project_file}"
RUN dotnet publish "{project_file}" -c Release -o /app/publish /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS final
WORKDIR /app
RUN adduser --disabled-password --gecos '' appuser && chown -R appuser /app
ENV ASPNETCORE_URLS=http://0.0.0.0:${{PORT:-8080}}
COPY --from=build /app/publish .
USER appuser
ENTRYPOINT ["dotnet", "{component_name}.dll"]
"""

    dockerignore_code = """**/bin/
**/obj/
**/Tests/
.git/
run_artifacts/
"""

    readme_code = f"""# {component_name}

Deterministic UI scaffold slice generated from Screen Contracts.

## Scope
- Structural UI scaffolds only
- Validation wiring
- Event wiring
- Navigation wiring
- Accessibility baseline
- Contract-conformance test hooks

## Out of scope
- Client-specific visual design decisions
- Brand customization beyond the shared Synthetix stylesheet
- Pixel-perfect layout work or wireframes

## Included screens
{chr(10).join(f"- {str(pkg.get('screen_name', '')).strip()} ({str(pkg.get('route', '')).strip()})" for pkg in package_rows)}

## Run
```bash
dotnet restore
dotnet build
dotnet test Tests/{component_name}.Tests.csproj
PORT=8080 dotnet run --project {project_file}
```
"""

    files = [
        ("Program.cs", "Application entrypoint and Razor Pages registration.", program_code),
        (project_file, "ASP.NET Core 8 project definition.", main_project_code),
        ("Pages/Home.cshtml", "Landing page listing scaffolded screens.", index_page_code),
        ("Pages/_ViewImports.cshtml", "Razor tag helper imports.", view_imports_code),
        ("Pages/_ViewStart.cshtml", "Razor layout defaults.", view_start_code),
        (f"wwwroot/css/{style_asset_name}", "Shared render-profile stylesheet for generated pages.", style_asset_code),
        ("Controllers/HealthController.cs", "Health and readiness endpoints.", health_controller_code),
        ("Models/UiScaffoldModels.cs", "Shared screen scaffold metadata models.", scaffold_models_code),
        ("Services/UiScaffoldRegistry.cs", "Serialized contract-derived scaffold registry.", registry_code),
        (test_project_file, "xUnit project for scaffold conformance tests.", test_project_code),
        ("Tests/UiContractConformanceTests.cs", "Contract conformance tests for scaffolded screens.", tests_code),
        ("Dockerfile", "Container build for the UI scaffold host.", dockerfile_code),
        (".dockerignore", "Docker build context exclusions.", dockerignore_code),
        ("README.md", "Build and run instructions for the UI scaffold.", readme_code),
        *page_file_rows,
    ]

    artifact_files = [
        {
            "path": path,
            "description": description,
            "code": code,
            "lines_of_code": _loc(code),
        }
        for path, description, code in files
    ]
    total_loc = sum(item["lines_of_code"] for item in artifact_files)

    return {
        "component_name": component_name,
        "language": "C#",
        "framework": "ASP.NET Core 8",
        "files": artifact_files,
        "dependencies": [
            "Microsoft.NET.Test.Sdk@17.11.1",
            "xunit@2.9.0",
            "xunit.runner.visualstudio@2.8.2",
        ],
        "environment_variables": ["PORT"],
        "docker_support": True,
        "total_loc": total_loc,
        "render_profile": {
            "profile_id": str(render_profile.get("profile_id", "")).strip(),
            "profile_version": str(render_profile.get("profile_version", "")).strip(),
            "stylesheet": style_asset_name,
        },
        "notes": "Deterministic UI scaffold slice generated from Screen Contracts with UI_SCAFFOLD annotations and the enterprise-neutral render profile.",
    }


def _build_csharp_ui_developer_slice(
    component: dict[str, Any],
    handoff: dict[str, Any],
    profile: dict[str, Any],
    prebuilt_ui_impl: dict[str, Any],
) -> dict[str, Any]:
    component_name = str(profile.get("component_name") or component.get("name") or handoff.get("component_name") or "UiFrontend").strip()
    render_profile = load_default_render_profile()
    style_asset_name, style_asset_code = _ui_style_asset()
    project_file = f"{component_name}.csproj"
    test_project_file = f"Tests/{component_name}.Tests.csproj"
    screens = profile.get("screens", []) if isinstance(profile.get("screens", []), list) else []
    prebuilt_files = _as_list(prebuilt_ui_impl.get("files"))

    package_rows: list[dict[str, Any]] = []
    page_rows: list[tuple[str, str, str]] = []
    event_registry_rows_by_screen: dict[str, list[str]] = {}
    screen_registry_rows: list[str] = []
    flow_assertions: list[str] = []
    landing_cards: list[str] = []

    for row in screens:
        if not isinstance(row, dict):
            continue
        screen_contract = _as_dict(row.get("screen_contract"))
        ui_scaffold_contract = _as_dict(row.get("ui_scaffold_contract"))
        if not screen_contract or not ui_scaffold_contract:
            continue

        package = build_ui_scaffold_package(screen_contract, ui_scaffold_contract)
        package_rows.append(package)

        screen_id = str(screen_contract.get("screen_id", "")).strip() or "screen"
        screen_name = str(screen_contract.get("screen_name", "")).strip() or _screen_class_name(screen_id)
        screen_description = str(screen_contract.get("description", "")).strip() or f"{screen_name} modernized from Screen Contract."
        class_name = _screen_class_name(screen_id)
        route = _relative_route(package.get("route", "/"))
        target_view_path = str(package.get("target_view_path", "")).strip() or f"Pages/{class_name}/Index.cshtml"
        package_path = f"Scaffolds/{screen_id}.ui_scaffold_package.json"
        page_model_path = f"{target_view_path}.cs"
        route_lookup = {
            str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip(): _relative_route(
                str(_as_dict(_as_dict(item.get("ui_scaffold_contract"))).get("route", "")).strip()
                or str(_as_dict(_as_dict(item.get("screen_contract")).get("navigation")).get("default_route", "")).strip()
                or "/"
            )
            for item in screens
            if isinstance(item, dict) and str(_as_dict(item.get("screen_contract")).get("screen_id", "")).strip()
        }
        fields = [
            field for field in _as_list(screen_contract.get("fields"))
            if isinstance(field, dict) and str(field.get("id", "")).strip()
        ]
        visible_fields = _screen_visible_fields(fields)
        field_order = [str(field.get("id", "")).strip() for field in visible_fields]
        event_map = {
            str(event.get("id", "")).strip(): event
            for event in _as_list(screen_contract.get("events"))
            if isinstance(event, dict) and str(event.get("id", "")).strip()
        }
        screen_event_registry_rows: list[str] = []
        event_methods: list[str] = []
        action_rows: list[str] = []

        fidelity = _as_dict(screen_contract.get("fidelity"))
        try:
            fidelity_score = float(fidelity.get("confidence_score", 0.0) or 0.0)
        except (TypeError, ValueError):
            fidelity_score = 0.0
        fidelity_level = str(fidelity.get("level", "")).strip() or "unknown"

        field_descriptor_rows: list[str] = []
        for index, field in enumerate(visible_fields, start=1):
            if not _screen_field_should_render(field):
                continue
            field_id = str(field.get("id", "")).strip()
            label = _screen_field_display_label(field)
            render_kind = _screen_field_render_kind(field)
            input_type = _screen_field_input_type(field)
            placeholder = _escape_csharp_string(_screen_field_placeholder(field))
            help_text = _escape_csharp_string(_screen_field_help_text(field))
            input_mode = _escape_csharp_string(_screen_field_input_mode(field))
            max_length = _screen_field_max_length(field)
            submittable = "true" if _screen_field_submittable(field) else "false"
            navigation_target = _escape_csharp_string(
                _screen_field_navigation_target(field, package=package, route_lookup=route_lookup)
                if render_kind == "nav"
                else ""
            )
            option_rows = ", ".join(
                f'"{_escape_csharp_string(option)}"'
                for option in _screen_field_option_values(field)
            )
            required = "true" if _screen_field_required(field) else "false"
            tab_order = int(field.get("tab_order", index) or index)
            rule_rows = []
            for rule in _as_list(field.get("validation")):
                if not isinstance(rule, dict):
                    continue
                params = _as_dict(rule.get("parameters"))
                max_value = params.get("max")
                if max_value in {None, ""}:
                    max_literal = "null"
                else:
                    try:
                        max_literal = str(int(max_value))
                    except (TypeError, ValueError):
                        max_literal = "null"
                rule_rows.append(
                    f'new UiValidationDescriptor("{_escape_csharp_string(str(rule.get("id", "")).strip())}", "{_escape_csharp_string(str(rule.get("kind", "")).strip().lower())}", "{_escape_csharp_string(_screen_validation_message(field, rule))}", {max_literal})'
                )
            rules_literal = f'new[] {{ {", ".join(rule_rows)} }}' if rule_rows else "Array.Empty<UiValidationDescriptor>()"
            radio_group_name = _escape_csharp_string(_screen_field_radio_group(field) if render_kind == "radio" else "")
            radio_group_label = _escape_csharp_string(_screen_field_radio_group_label(field) if render_kind == "radio" else "")
            option_value = _escape_csharp_string(_screen_field_radio_option_value(field) if render_kind == "radio" else "")
            binding_name = _escape_csharp_string(radio_group_name if render_kind == "radio" else field_id)
            field_descriptor_rows.append(
                f'                ["{field_id}"] = new UiFieldDescriptor("{field_id}", "{_escape_csharp_string(label)}", "{render_kind}", "{input_type}", {required}, {submittable}, {tab_order}, "{placeholder}", "{help_text}", "{input_mode}", {max_length if max_length is not None else "null"}, "{navigation_target}", "{binding_name}", "{radio_group_name}", "{radio_group_label}", "{option_value}", new[] {{ {option_rows} }}, {rules_literal}),'
            )

        section_rows = [
            section for section in _as_list(_as_dict(screen_contract.get("structure")).get("sections"))
            if isinstance(section, dict)
        ]
        if not section_rows:
            section_rows = [
                {
                    "id": "sec_main",
                    "label": screen_name,
                    "order": 1,
                    "field_ids": field_order,
                }
            ]
        section_descriptor_rows: list[str] = []
        for section in sorted(section_rows, key=lambda item: int(item.get("order", 0) or 0)):
            section_id = str(section.get("id", "")).strip() or "sec_main"
            section_label = str(section.get("label", "")).strip() or screen_name
            section_order = int(section.get("order", 1) or 1)
            field_ids = [
                str(field_id).strip()
                for field_id in _as_list(section.get("field_ids"))
                if str(field_id).strip() and str(field_id).strip() in field_order
            ] or field_order
            if not field_ids:
                continue
            quoted_field_ids = ", ".join(f'"{field_id}"' for field_id in field_ids)
            section_descriptor_rows.append(
                f'                new UiSectionDescriptor("{section_id}", "{_escape_csharp_string(section_label)}", {section_order}, new[] {{ {quoted_field_ids} }}),'
            )

        for event_id, event in event_map.items():
            event_name = str(event.get("name", "")).strip() or event_id
            method_name = _pascal_identifier(event_id)
            targets = [
                str(step.get("target", "")).strip()
                for step in _as_list(event.get("steps"))
                if isinstance(step, dict) and str(step.get("target", "")).strip()
            ]
            quoted_targets = ", ".join(f'"{target}"' for target in targets)
            navigation_target = _screen_event_navigation_target(event, route)
            success_message = _screen_event_success_message(event)
            screen_event_registry_rows.append(
                f'            ["{event_id}"] = new UiEventDefinition("{_escape_csharp_string(event_name)}", new[] {{ {quoted_targets} }}, "{_escape_csharp_string(navigation_target)}", "{_escape_csharp_string(success_message)}"),'
            )
            event_methods.append(f'    public IActionResult OnPost{method_name}() => HandleEvent("{event_id}");')
            flow_assertions.append(f'        Assert.Contains("{event_id}", UiEventRegistry.Registry["{screen_id}"].Keys);')
            for target in targets:
                flow_assertions.append(f'        Assert.Contains("{target}", UiEventRegistry.Registry["{screen_id}"]["{event_id}"].Targets);')

        for action in _as_list(_as_dict(screen_contract.get("structure")).get("actions")):
            if not isinstance(action, dict):
                continue
            action_event_id = str(action.get("event_id", "")).strip()
            action_label = str(action.get("label", "")).strip() or action_event_id or "Submit"
            action_kind = str(action.get("kind", "")).strip().lower() or "secondary"
            action_placement = str(action.get("placement", "")).strip().lower() or "footer"
            target_hint = _screen_event_target_hint(event_map.get(action_event_id, {}), route)
            action_rows.append(
                f'                new UiActionDescriptor("{action_event_id}", "{_escape_csharp_string(action_label)}", "{action_kind}", "{action_placement}", "{_escape_csharp_string(target_hint)}"),'
            )

        page_code = f"""@page "{route}"
@model {component_name}.Pages.{class_name}.IndexModel
@{{
    var descriptor = Model.Descriptor;
}}
<!-- UI_SCAFFOLD -->
<head>
    <link rel="stylesheet" href="/css/{style_asset_name}" />
</head>
<main class="screen-shell" aria-label="@descriptor.ScreenName">
    <header class="screen-header">
        <p class="meta-chip">Contract: @descriptor.ScreenId</p>
        <h1>@descriptor.ScreenName</h1>
        <p>@descriptor.Description</p>
        <div class="screen-meta">
            <span class="meta-chip">Route @descriptor.DefaultRoute</span>
            <span class="meta-chip">Fidelity @descriptor.FidelityLevel (@descriptor.FidelityScore.ToString("0.00"))</span>
            <span class="meta-chip">@descriptor.Actions.Count action(s)</span>
        </div>
    </header>
    @if (Model.Errors.Count > 0)
    {{
        <section class="validation-summary" aria-live="polite">
            <strong>Validation summary</strong>
            <ul>
            @foreach (var error in Model.Errors)
            {{
                <li><strong>@error.Key</strong>: @error.Value</li>
            }}
            </ul>
        </section>
    }}
    @if (!string.IsNullOrWhiteSpace(Model.FormMessage))
    {{
        <section class="status-panel @(Model.FormStatus == "success" ? "status-panel-success" : "status-panel-error")" aria-live="polite">
            <strong>@Model.FormMessage</strong>
            @if (Model.ExecutedTargets.Count > 0)
            {{
                <ul class="executed-targets">
                @foreach (var target in Model.ExecutedTargets)
                {{
                    <li>@target</li>
                }}
                </ul>
            }}
            @if (!string.IsNullOrWhiteSpace(Model.NavigationTarget))
            {{
                <p>Navigation target: <code>@Model.NavigationTarget</code></p>
            }}
        </section>
    }}
    @if (descriptor.Fields.Values.Any(field => field.RenderKind == "nav"))
    {{
        <nav class="ui-scaffold-navigation" aria-label="Legacy navigation menu">
        @foreach (var navField in descriptor.Fields.Values.Where(field => field.RenderKind == "nav").OrderBy(field => field.TabOrder))
        {{
            <a class="ui-scaffold-nav-link" href="@navField.NavigationTarget">@navField.Label</a>
        }}
        </nav>
    }}
    @if (descriptor.Sections.Any(section => section.FieldIds.Any(fieldId => descriptor.Fields[fieldId].RenderKind != "nav")) || descriptor.Actions.Count > 0)
    {{
    <form method="post">
        @foreach (var sectionItem in descriptor.Sections)
        {{
            var renderedRadioGroups = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            <section class="screen-section" aria-labelledby="@(sectionItem.Id + "_heading")">
                <h2 id="@(sectionItem.Id + "_heading")">@sectionItem.Label</h2>
                <div class="field-grid">
                @foreach (var fieldId in sectionItem.FieldIds)
                {{
                    var field = descriptor.Fields[fieldId];
                    if (field.RenderKind == "nav")
                    {{
                        continue;
                    }}
                    if (field.RenderKind == "radio" && !renderedRadioGroups.Add(field.RadioGroupName))
                    {{
                        continue;
                    }}
                    <div class="field-card @(field.RenderKind == "display" ? "field-card-display" : field.RenderKind == "fieldset" ? "field-card-annotation" : string.Empty)" data-field-id="@field.FieldId">
                        @if (field.RenderKind == "fieldset")
                        {{
                            <fieldset class="ui-scaffold-group">
                                <legend>@field.Label</legend>
                            </fieldset>
                        }}
                        else if (field.RenderKind == "display")
                        {{
                            <label for="@field.FieldId">@field.Label</label>
                            <output id="@field.FieldId" aria-live="polite">@Model.GetDisplayValue(field.FieldId)</output>
                        }}
                        else if (field.RenderKind == "textarea")
                        {{
                            <label for="@field.FieldId">@field.Label @if (field.Required) {{ <span aria-hidden="true">*</span> }}</label>
                            <textarea id="@field.FieldId" name="@field.BindingName" rows="4" placeholder="@field.Placeholder" aria-describedby="@(field.FieldId + "_help")">@Model.GetValue(field.BindingName)</textarea>
                        }}
                        else if (field.RenderKind == "select")
                        {{
                            <label for="@field.FieldId">@field.Label @if (field.Required) {{ <span aria-hidden="true">*</span> }}</label>
                            <select id="@field.FieldId" name="@field.BindingName" aria-describedby="@(field.FieldId + "_help")">
                                @foreach (var option in field.Options)
                                {{
                                    <option value="@option" selected="@(string.Equals(Model.GetValue(field.BindingName), option, StringComparison.OrdinalIgnoreCase) ? "selected" : null)">@option</option>
                                }}
                            </select>
                        }}
                        else if (field.RenderKind == "radio")
                        {{
                            var groupedFields = sectionItem.FieldIds
                                .Select(candidateId => descriptor.Fields[candidateId])
                                .Where(candidate => candidate.RenderKind == "radio" && string.Equals(candidate.RadioGroupName, field.RadioGroupName, StringComparison.OrdinalIgnoreCase))
                                .OrderBy(candidate => candidate.TabOrder)
                                .ToList();
                            <fieldset class="ui-scaffold-choice">
                                <legend>@field.RadioGroupLabel</legend>
                                @foreach (var optionField in groupedFields)
                                {{
                                    <label class="ui-scaffold-choice-option">
                                        <input type="radio" id="@(optionField.FieldId + "_" + optionField.OptionValue)" name="@field.BindingName" value="@optionField.OptionValue" checked="@(string.Equals(Model.GetValue(field.BindingName), optionField.OptionValue, StringComparison.OrdinalIgnoreCase) ? "checked" : null)" />
                                        <span>@optionField.OptionValue</span>
                                    </label>
                                }}
                            </fieldset>
                        }}
                        else if (field.RenderKind == "checkbox")
                        {{
                            <label>
                                <input type="checkbox" id="@field.FieldId" name="@field.FieldId" value="true" checked="@(string.Equals(Model.GetValue(field.FieldId), "true", StringComparison.OrdinalIgnoreCase) ? "checked" : null)" />
                                <span>@field.Label</span>
                            </label>
                        }}
                        else
                        {{
                            <label for="@field.FieldId">@field.Label @if (field.Required) {{ <span aria-hidden="true">*</span> }}</label>
                            <input type="@field.InputType" inputmode="@field.InputMode" maxlength="@(field.MaxLength?.ToString() ?? string.Empty)" id="@field.FieldId" name="@field.BindingName" value="@Model.GetValue(field.BindingName)" placeholder="@field.Placeholder" aria-describedby="@(field.FieldId + "_help")" />
                        }}
                        @if (!string.IsNullOrWhiteSpace(field.HelpText) && field.RenderKind != "display" && field.RenderKind != "fieldset" && field.RenderKind != "nav")
                        {{
                            <p class="field-help" id="@(field.FieldId + "_help")">@field.HelpText</p>
                        }}
                        @if (Model.Errors.ContainsKey(field.FieldId))
                        {{
                            <p class="field-error" data-error-for="@field.FieldId">@Model.Errors[field.FieldId]</p>
                        }}
                    </div>
                }}
                </div>
            </section>
        }}
        <nav class="action-bar" aria-label="Screen actions">
        @foreach (var action in descriptor.Actions)
        {{
            <button class="action-button action-button-@action.Kind" type="submit" formaction="?handler=@Model.HandlerName(action.EventId)">
                <span>@action.Label</span>
                <small>@action.TargetHint</small>
            </button>
        }}
        </nav>
    </form>
    }}
</main>
"""

        page_model_code = f"""using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;
using {component_name}.Services;

namespace {component_name}.Pages.{class_name};

public sealed class IndexModel : PageModel
{{
    private readonly ScreenValidationService ValidationService;
    private readonly UiEventExecutionService EventExecutionService;
    private const string ScreenKey = "{screen_id}";
    private const string DefaultRoute = "{route}";

    public IndexModel(ScreenValidationService validationService, UiEventExecutionService eventExecutionService)
    {{
        ValidationService = validationService;
        EventExecutionService = eventExecutionService;
    }}

    [BindProperty]
    public Dictionary<string, string> State {{ get; set; }} = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, string> Errors {{ get; }} = new(StringComparer.OrdinalIgnoreCase);
    public string LastTriggeredEvent {{ get; private set; }} = string.Empty;
    public string FormStatus {{ get; private set; }} = string.Empty;
    public string FormMessage {{ get; private set; }} = string.Empty;
    public List<string> ExecutedTargets {{ get; }} = new();
    public string NavigationTarget {{ get; private set; }} = string.Empty;
    public Dictionary<string, string> DisplayValues {{ get; }} = new(StringComparer.OrdinalIgnoreCase);
    public UiScreenDescriptor Descriptor => UiScreenRegistry.Screens[ScreenKey];

    public void OnGet()
    {{
        EnsureDefaults();
        EnsureDisplayValues();
    }}

    public string GetValue(string bindingName) => State.TryGetValue(bindingName, out var value) ? value : string.Empty;
    public string GetDisplayValue(string fieldId) => DisplayValues.TryGetValue(fieldId, out var value) && !string.IsNullOrWhiteSpace(value) ? value : "—";

    public string HandlerName(string eventId) => eventId switch
    {{
{chr(10).join(f'        "{event_id}" => "{_pascal_identifier(event_id)}",' for event_id in event_map)}
        _ => "Submit",
    }};

    private void EnsureDefaults()
    {{
        State["screenId"] = ScreenKey;
        foreach (var field in Descriptor.Fields.Values)
        {{
            var key = field.BindingName;
            if (!string.IsNullOrWhiteSpace(key) && !State.ContainsKey(key))
            {{
                State[key] = string.Empty;
            }}
        }}
    }}

    private void EnsureDisplayValues()
    {{
        foreach (var field in Descriptor.Fields.Values.Where(field => field.RenderKind == "display"))
        {{
            if (!DisplayValues.ContainsKey(field.FieldId))
            {{
                DisplayValues[field.FieldId] = string.Empty;
            }}
        }}
    }}

    private IActionResult HandleEvent(string eventId)
    {{
        EnsureDefaults();
        EnsureDisplayValues();
        ValidationService.ValidateScreen(ScreenKey, State, Errors);
        if (Errors.Count > 0)
        {{
            FormStatus = "error";
            FormMessage = "Please correct the highlighted fields and retry.";
            return Page();
        }}

        var result = EventExecutionService.Execute(ScreenKey, eventId, State);
        LastTriggeredEvent = eventId;
        FormStatus = "success";
        FormMessage = result.Message;
        NavigationTarget = result.NavigationTarget;
        ExecutedTargets.Clear();
        ExecutedTargets.AddRange(result.Targets);
        if (!string.IsNullOrWhiteSpace(result.NavigationTarget)
            && result.NavigationTarget.StartsWith("/")
            && !string.Equals(result.NavigationTarget, DefaultRoute, StringComparison.OrdinalIgnoreCase))
        {{
            return Redirect(result.NavigationTarget);
        }}

        return Page();
    }}

{chr(10).join(event_methods) if event_methods else '    public IActionResult OnPost() => Page();'}
}}
"""

        page_rows.extend(
            [
                (target_view_path, f"Usable UI page for {screen_name}.", page_code),
                (page_model_path, f"Page model with event execution hooks for {screen_name}.", page_model_code),
                (package_path, f"Serialized UI scaffold package for {screen_name}.", _json_literal(package)),
            ]
        )
        event_registry_rows_by_screen[screen_id] = list(screen_event_registry_rows)
        screen_registry_rows.append(
            f"""        ["{screen_id}"] = new UiScreenDescriptor(
            "{screen_id}",
            "{_escape_csharp_string(screen_name)}",
            "{_escape_csharp_string(screen_description)}",
            "{route}",
            "{fidelity_level}",
            {fidelity_score:.2f},
            new[]
            {{
{chr(10).join(section_descriptor_rows)}
            }},
            new Dictionary<string, UiFieldDescriptor>(StringComparer.OrdinalIgnoreCase)
            {{
{chr(10).join(field_descriptor_rows)}
            }},
            new[]
            {{
{chr(10).join(action_rows) if action_rows else '                new UiActionDescriptor("", "Submit", "primary", "footer", "No downstream targets"),'}
            }}
        ),"""
        )
        landing_cards.append(
            f"""        <article class="screen-card">
            <h2><a href="{route}">{_escape_csharp_string(screen_name)}</a></h2>
            <p>{_escape_csharp_string(screen_description)}</p>
            <dl>
                <div><dt>Route</dt><dd><code>{route}</code></dd></div>
                <div><dt>Actions</dt><dd>{len(action_rows)}</dd></div>
                <div><dt>Fidelity</dt><dd>{fidelity_level} ({fidelity_score:.2f})</dd></div>
            </dl>
        </article>"""
        )

    program_code = f"""using {component_name}.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddRazorPages();
builder.Services.AddControllers();
builder.Services.AddHttpClient();
builder.Services.AddSingleton<ScreenValidationService>();
builder.Services.AddSingleton<UiEventExecutionService>();
builder.Services.AddSingleton<UiEventRegistry>();
builder.Services.AddSingleton<UiScreenRegistry>();

var app = builder.Build();

app.UseStaticFiles();
app.MapGet("/health", () => Results.Json(new {{ status = "healthy" }}));
app.MapGet("/ready", () => Results.Json(new {{ status = "ready" }}));
app.MapRazorPages();
app.MapControllers();

app.Run();
"""

    project_code = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <Compile Remove="Tests/**/*.cs" />
    <Content Remove="Tests/**/*.cs" />
    <None Remove="Tests/**/*.cs" />
  </ItemGroup>
</Project>
"""

    landing_code = f"""@page "/"
<head>
    <link rel="stylesheet" href="/css/{style_asset_name}" />
</head>
<main class="landing-shell">
    <h1>{component_name} UI Developer Output</h1>
    <p>Behavior-rich frontend generated from Screen Contracts and UI scaffolds, with validation, event targets, and navigation metadata surfaced in the page.</p>
    <section class="screen-grid">
{chr(10).join(landing_cards) if landing_cards else '        <article class="screen-card"><p>No screens available.</p></article>'}
    </section>
</main>
"""

    registry_blocks = "\n".join(
        [
            f'            ["{str(pkg.get("screen_id", "")).strip()}"] = new(StringComparer.OrdinalIgnoreCase)\n'
            "            {\n"
            + ("\n".join(event_registry_rows_by_screen.get(str(pkg.get("screen_id", "")).strip(), [])) or "")
            + "\n            },"
            for pkg in package_rows
        ]
    )

    registry_code = f"""namespace {component_name}.Services;

public sealed record UiEventDefinition(string Name, IReadOnlyList<string> Targets, string NavigationTarget, string SuccessMessage);

public sealed class UiEventRegistry
{{
    public static readonly Dictionary<string, Dictionary<string, UiEventDefinition>> Registry =
        new(StringComparer.OrdinalIgnoreCase)
        {{
{registry_blocks}
        }};
}}
"""

    screen_registry_code = f"""namespace {component_name}.Services;

public sealed record UiValidationDescriptor(string Id, string Kind, string Message, int? MaxLength);
public sealed record UiFieldDescriptor(
    string FieldId,
    string Label,
    string RenderKind,
    string InputType,
    bool Required,
    bool Submittable,
    int TabOrder,
    string Placeholder,
    string HelpText,
    string InputMode,
    int? MaxLength,
    string NavigationTarget,
    string BindingName,
    string RadioGroupName,
    string RadioGroupLabel,
    string OptionValue,
    IReadOnlyList<string> Options,
    IReadOnlyList<UiValidationDescriptor> Rules);
public sealed record UiSectionDescriptor(string Id, string Label, int Order, IReadOnlyList<string> FieldIds);
public sealed record UiActionDescriptor(string EventId, string Label, string Kind, string Placement, string TargetHint);
public sealed record UiScreenDescriptor(
    string ScreenId,
    string ScreenName,
    string Description,
    string DefaultRoute,
    string FidelityLevel,
    double FidelityScore,
    IReadOnlyList<UiSectionDescriptor> Sections,
    IReadOnlyDictionary<string, UiFieldDescriptor> Fields,
    IReadOnlyList<UiActionDescriptor> Actions);

public sealed class UiScreenRegistry
{{
    public static readonly Dictionary<string, UiScreenDescriptor> Screens =
        new(StringComparer.OrdinalIgnoreCase)
        {{
{chr(10).join(screen_registry_rows)}
        }};
}}
"""

    validation_service_code = f"""namespace {component_name}.Services;

public sealed class ScreenValidationService
{{
    public void ValidateScreen(string screenId, IDictionary<string, string> state, IDictionary<string, string> errors)
    {{
        errors.Clear();
        if (!UiScreenRegistry.Screens.TryGetValue(screenId, out var descriptor))
        {{
            errors["screen"] = "Unknown screen metadata.";
            return;
        }}

        foreach (var field in descriptor.Fields.Values.OrderBy(field => field.TabOrder))
        {{
            if (!field.Submittable)
            {{
                continue;
            }}
            var stateKey = string.IsNullOrWhiteSpace(field.BindingName) ? field.FieldId : field.BindingName;
            var value = state.TryGetValue(stateKey, out var fieldValue)
                ? (fieldValue ?? string.Empty).Trim()
                : string.Empty;
            state[stateKey] = value;

            if (field.Required && string.IsNullOrWhiteSpace(value))
            {{
                errors[field.FieldId] = $"{{field.Label}} is required.";
                continue;
            }}

            if (field.MaxLength is int maxLength && value.Length > maxLength)
            {{
                errors[field.FieldId] = $"{{field.Label}} must be {{maxLength}} characters or fewer.";
                continue;
            }}

            if (!string.IsNullOrWhiteSpace(value)
                && field.Rules.Any(rule => rule.Kind == "numeric")
                && !value.All(char.IsDigit))
            {{
                errors[field.FieldId] = $"{{field.Label}} must be numeric.";
            }}
        }}
    }}
}}
"""

    event_service_code = f"""namespace {component_name}.Services;

public sealed record UiEventExecutionResult(string EventId, string Message, string NavigationTarget, IReadOnlyList<string> Targets);

public sealed class UiEventExecutionService
{{
    private readonly IHttpClientFactory HttpClientFactory;

    public UiEventExecutionService(IHttpClientFactory httpClientFactory)
    {{
        HttpClientFactory = httpClientFactory;
    }}

    public UiEventExecutionResult Execute(string screenId, string eventId, IDictionary<string, string> state)
    {{
        if (!UiEventRegistry.Registry.TryGetValue(screenId, out var screenEvents) || !screenEvents.TryGetValue(eventId, out var definition))
        {{
            return new UiEventExecutionResult(eventId, "Unable to resolve the requested screen action.", string.Empty, Array.Empty<string>());
        }}

        state["lastExecutedScreen"] = screenId;
        state["lastExecutedEvent"] = eventId;
        state["lastExecutedAt"] = DateTimeOffset.UtcNow.ToString("O");
        foreach (var target in definition.Targets)
        {{
            if (!target.Contains(" ", StringComparison.Ordinal))
            {{
                continue;
            }}
            state["lastApiTarget"] = target;
            _ = HttpClientFactory.CreateClient();
            // TODO: Build the request payload from Screen Contract bindings and invoke the scoped API target.
        }}
        return new UiEventExecutionResult(eventId, definition.SuccessMessage, definition.NavigationTarget, definition.Targets);
    }}
}}
"""

    controller_code = f"""using Microsoft.AspNetCore.Mvc;

namespace {component_name}.Controllers;

[ApiController]
public sealed class HealthController : ControllerBase
{{
    [HttpGet("/health")]
    public IActionResult Health() => Ok(new {{ status = "healthy" }});

    [HttpGet("/ready")]
    public IActionResult Ready() => Ok(new {{ status = "ready" }});
}}
"""

    test_project_code = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <IsPackable>false</IsPackable>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../{project_file}" />
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />
    <PackageReference Include="xunit" Version="2.9.0" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2" />
  </ItemGroup>
</Project>
"""

    descriptor_screen_id = package_rows[0]["screen_id"] if package_rows else "screen"
    tests_code = f"""using {component_name}.Services;
using Xunit;

namespace {component_name}.Tests;

public sealed class UiFlowIntegrationTests
{{
    [Fact]
    public void Registry_contains_contract_backed_ui_events()
    {{
{chr(10).join(flow_assertions) if flow_assertions else '        Assert.NotNull(UiEventRegistry.Registry);'}
    }}

    [Fact]
    public void Screen_registry_exposes_sections_fields_and_actions()
    {{
        Assert.NotEmpty(UiScreenRegistry.Screens);
        var descriptor = UiScreenRegistry.Screens["{descriptor_screen_id}"];
        Assert.NotEmpty(descriptor.Sections);
        Assert.NotEmpty(descriptor.Fields);
        Assert.NotEmpty(descriptor.Actions);
    }}
}}
"""

    dockerfile_code = f"""FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY . .
RUN dotnet restore "{project_file}"
RUN dotnet publish "{project_file}" -c Release -o /app/publish /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS final
WORKDIR /app
RUN adduser --disabled-password --gecos '' appuser && chown -R appuser /app
ENV ASPNETCORE_URLS=http://0.0.0.0:${{PORT:-8080}}
COPY --from=build /app/publish .
USER appuser
ENTRYPOINT ["dotnet", "{component_name}.dll"]
"""

    dockerignore_code = """**/bin/
**/obj/
**/Tests/
.git/
run_artifacts/
"""

    readme_code = f"""# {component_name}

UI Developer output generated from Screen Contracts and prebuilt UI scaffolds.

## Included behavior
- screen state and event handlers
- richer validation and status messaging
- event target registry and navigation outcomes
- section-aware page composition
- contract-backed UI tests

## Out of scope
- visual design system decisions
- final styling and branding

## Prebuilt scaffold inputs
- files inherited from UI Scaffold Agent: {len(prebuilt_files)}

## Run
```bash
dotnet restore
dotnet build
dotnet test Tests/{component_name}.Tests.csproj
PORT=8080 dotnet run --project {project_file}
```
"""

    files = [
        ("Program.cs", "Application entrypoint for the UI developer output.", program_code),
        (project_file, "ASP.NET Core 8 project definition.", project_code),
        ("Pages/Home.cshtml", "Landing page for generated screens.", landing_code),
        ("Pages/_ViewImports.cshtml", "Razor imports.", "@using Microsoft.AspNetCore.Mvc.RazorPages\n@addTagHelper *, Microsoft.AspNetCore.Mvc.TagHelpers\n"),
        ("Pages/_ViewStart.cshtml", "Razor defaults.", "@{\n    Layout = null;\n}\n"),
        (f"wwwroot/css/{style_asset_name}", "Shared render-profile stylesheet for generated pages.", style_asset_code),
        ("Controllers/HealthController.cs", "Health endpoints.", controller_code),
        ("Services/UiScreenRegistry.cs", "Registry of contract-backed screen metadata.", screen_registry_code),
        ("Services/UiEventRegistry.cs", "Registry of contract-backed UI events.", registry_code),
        ("Services/ScreenValidationService.cs", "Validation service for screen state.", validation_service_code),
        ("Services/UiEventExecutionService.cs", "Event execution service.", event_service_code),
        (test_project_file, "xUnit test project.", test_project_code),
        ("Tests/UiFlowIntegrationTests.cs", "UI flow integration tests.", tests_code),
        ("Dockerfile", "Container build for the UI developer output.", dockerfile_code),
        (".dockerignore", "Docker build exclusions.", dockerignore_code),
        ("README.md", "Build and run instructions.", readme_code),
        *page_rows,
    ]

    artifact_files = [
        {
            "path": path,
            "description": description,
            "code": code,
            "lines_of_code": _loc(code),
        }
        for path, description, code in files
    ]
    total_loc = sum(item["lines_of_code"] for item in artifact_files)
    return {
        "component_name": component_name,
        "language": "C#",
        "framework": "ASP.NET Core 8",
        "files": artifact_files,
        "dependencies": [
            "Microsoft.NET.Test.Sdk@17.11.1",
            "xunit@2.9.0",
            "xunit.runner.visualstudio@2.8.2",
        ],
        "environment_variables": ["PORT"],
        "docker_support": True,
        "total_loc": total_loc,
        "render_profile": {
            "profile_id": str(render_profile.get("profile_id", "")).strip(),
            "profile_version": str(render_profile.get("profile_version", "")).strip(),
            "stylesheet": style_asset_name,
        },
        "notes": "UI Developer output generated from Screen Contracts and prebuilt UI scaffolds with the enterprise-neutral render profile, preserving contract behavior without inventing business logic.",
    }


def _build_csharp_experience_shell_slice(
    component: dict[str, Any],
    handoff: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    component_name = str(component.get("name") or handoff.get("component_name") or "ExperienceShell").strip()
    namespace = _pascal_identifier(component_name)
    project_file = f"{component_name}.csproj"
    test_project_file = f"Tests/{component_name}.Tests.csproj"
    endpoints = list(profile.get("endpoints", []))
    endpoint_map = {str(item.get("name", "")).strip().lower(): item for item in endpoints if isinstance(item, dict)}
    splash_path = str(endpoint_map.get("splash", {}).get("path") or "/experienceshell/splash")
    menu_path = str(endpoint_map.get("menu", {}).get("path") or "/experienceshell/menu")
    mdi_path = str(endpoint_map.get("mdi", {}).get("path") or "/experienceshell/mdi")
    splash_expected = str(endpoint_map.get("splash", {}).get("expected_output") or "Returns the splash shell state.")
    menu_expected = str(endpoint_map.get("menu", {}).get("expected_output") or "Returns the menu shell state.")
    mdi_expected = str(endpoint_map.get("mdi", {}).get("expected_output") or "Returns the MDI shell state.")

    models_code = f"""namespace {namespace}.Models;

public static class ExperienceShellRoutes
{{
    public const string Splash = "{splash_path}";
    public const string Menu = "{menu_path}";
    public const string Mdi = "{mdi_path}";
}}

public sealed record ShellViewResponse(
    string ViewName,
    string Title,
    string[] Actions,
    string StatusMessage);
"""

    service_contract_code = f"""using {namespace}.Models;

namespace {namespace}.Services;

public interface IExperienceShellService
{{
    ShellViewResponse GetSplash();
    ShellViewResponse GetMenu();
    ShellViewResponse GetMdi();
}}
"""

    service_impl_code = f"""using {namespace}.Models;

namespace {namespace}.Services;

public sealed class ExperienceShellService : IExperienceShellService
{{
    public ShellViewResponse GetSplash() => new(
        ViewName: "Splash",
        Title: "BANK_SYSTEM",
        Actions: ["ContinueToMenu"],
        StatusMessage: "{_escape_csharp_string(splash_expected)}");

    public ShellViewResponse GetMenu() => new(
        ViewName: "Menu",
        Title: "Main Menu",
        Actions: ["Customers", "Transactions", "Reports", "Settings"],
        StatusMessage: "{_escape_csharp_string(menu_expected)}");

    public ShellViewResponse GetMdi() => new(
        ViewName: "Mdi",
        Title: "Workspace",
        Actions: ["OpenCustomer", "OpenDeposit", "OpenWithdraw", "OpenReports"],
        StatusMessage: "{_escape_csharp_string(mdi_expected)}");
}}
"""

    controller_code = f"""using {namespace}.Models;
using {namespace}.Services;
using Microsoft.AspNetCore.Mvc;

namespace {namespace}.Controllers;

[ApiController]
public sealed class ExperienceShellController : ControllerBase
{{
    private readonly IExperienceShellService _service;

    public ExperienceShellController(IExperienceShellService service)
    {{
        _service = service;
    }}

    [HttpGet(ExperienceShellRoutes.Splash)]
    public ActionResult<ShellViewResponse> Splash() => Ok(_service.GetSplash());

    [HttpGet(ExperienceShellRoutes.Menu)]
    public ActionResult<ShellViewResponse> Menu() => Ok(_service.GetMenu());

    [HttpGet(ExperienceShellRoutes.Mdi)]
    public ActionResult<ShellViewResponse> Mdi() => Ok(_service.GetMdi());
}}
"""

    health_controller_code = f"""using Microsoft.AspNetCore.Mvc;

namespace {namespace}.Controllers;

[ApiController]
public sealed class HealthController : ControllerBase
{{
    [HttpGet("/health")]
    public IActionResult Health() => Ok(new {{ status = "healthy" }});

    [HttpGet("/ready")]
    public IActionResult Ready() => Ok(new {{ status = "ready" }});
}}
"""

    program_code = f"""using {namespace}.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddControllers();
builder.Services.AddRazorPages();
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSingleton<IExperienceShellService, ExperienceShellService>();

var app = builder.Build();
app.UseStaticFiles();
app.MapRazorPages();
app.MapControllers();
app.Run();

public partial class Program;
"""

    main_project_code = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
</Project>
"""

    view_imports_code = """@addTagHelper *, Microsoft.AspNetCore.Mvc.TagHelpers
"""

    index_code = f"""@page
@model dynamic
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8" />
    <title>{component_name}</title>
</head>
<body>
    <main>
        <h1>{component_name}</h1>
        <p>Legacy navigation shell modernized as a deterministic ASP.NET Core 8 slice.</p>
        <ul>
            <li><a href="{splash_path}">Splash</a></li>
            <li><a href="{menu_path}">Menu</a></li>
            <li><a href="{mdi_path}">Workspace</a></li>
        </ul>
    </main>
</body>
</html>
"""

    test_project_code = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <IsPackable>false</IsPackable>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.1" />
    <PackageReference Include="xunit" Version="2.9.0" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.8.2">
      <IncludeAssets>runtime; build; native; contentfiles; analyzers; buildtransitive</IncludeAssets>
      <PrivateAssets>all</PrivateAssets>
    </PackageReference>
  </ItemGroup>

  <ItemGroup>
    <ProjectReference Include="..\\{project_file}" />
  </ItemGroup>
</Project>
"""

    tests_code = f"""using {namespace}.Models;
using {namespace}.Services;

namespace {namespace}.Tests;

public sealed class ExperienceShellParityTests
{{
    [Fact]
    public void Splash_route_is_stable() => Assert.Equal("{splash_path}", ExperienceShellRoutes.Splash);

    [Fact]
    public void Menu_route_is_stable() => Assert.Equal("{menu_path}", ExperienceShellRoutes.Menu);

    [Fact]
    public void Mdi_route_is_stable() => Assert.Equal("{mdi_path}", ExperienceShellRoutes.Mdi);

    [Fact]
    public void Service_returns_expected_shell_views()
    {{
        var service = new ExperienceShellService();

        var splash = service.GetSplash();
        var menu = service.GetMenu();
        var mdi = service.GetMdi();

        Assert.Equal("Splash", splash.ViewName);
        Assert.Contains("ContinueToMenu", splash.Actions);
        Assert.Contains("Customers", menu.Actions);
        Assert.Contains("OpenCustomer", mdi.Actions);
    }}
}}
"""

    dockerfile_code = f"""FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY . .
RUN dotnet restore "{project_file}"
RUN dotnet publish "{project_file}" -c Release -o /app/publish /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS final
WORKDIR /app
RUN adduser --disabled-password --gecos '' appuser && chown -R appuser /app
ENV ASPNETCORE_URLS=http://0.0.0.0:${{PORT:-8080}}
COPY --from=build /app/publish .
USER appuser
ENTRYPOINT ["dotnet", "{component_name}.dll"]
"""

    dockerignore_code = """**/bin/
**/obj/
**/Tests/
.git/
run_artifacts/
"""

    readme_code = f"""# {component_name}

Deterministic brownfield experience-shell slice preserving splash, menu, and MDI navigation endpoints.

## Included behavior
- Implements `GET {splash_path}`, `GET {menu_path}`, and `GET {mdi_path}`
- Preserves the legacy shell entry views for splash, menu, and MDI workspace navigation
- Includes parity-oriented route and service tests

## Environment variables
- `PORT`

## Run
```bash
dotnet restore
dotnet build
dotnet test Tests/{component_name}.Tests.csproj
PORT=8080 dotnet run --project {project_file}
```
"""

    files = [
        ("Program.cs", "Application entrypoint and service registration.", program_code),
        (project_file, "ASP.NET Core 8 project definition.", main_project_code),
        ("Controllers/ExperienceShellController.cs", "Experience shell API controller.", controller_code),
        ("Controllers/HealthController.cs", "Health and readiness endpoints.", health_controller_code),
        ("Models/ExperienceShellContracts.cs", "Routes and shell view models.", models_code),
        ("Services/IExperienceShellService.cs", "Experience shell service contract.", service_contract_code),
        ("Services/ExperienceShellService.cs", "Deterministic shell state service.", service_impl_code),
        ("Pages/Index.cshtml", "Simple navigation landing page.", index_code),
        ("Pages/_ViewImports.cshtml", "Razor tag helper imports.", view_imports_code),
        (test_project_file, "xUnit test project for shell parity coverage.", test_project_code),
        ("Tests/ExperienceShellParityTests.cs", "Regression-oriented shell parity tests.", tests_code),
        ("Dockerfile", "Container build for the experience shell.", dockerfile_code),
        (".dockerignore", "Docker build context exclusions.", dockerignore_code),
        ("README.md", "Build and run instructions for the component.", readme_code),
    ]

    artifact_files = [
        {
            "path": path,
            "description": description,
            "code": code,
            "lines_of_code": _loc(code),
        }
        for path, description, code in files
    ]
    total_loc = sum(item["lines_of_code"] for item in artifact_files)

    return {
        "component_name": component_name,
        "language": "C#",
        "framework": "ASP.NET Core 8",
        "files": artifact_files,
        "dependencies": [
            "Microsoft.NET.Test.Sdk@17.11.1",
            "xunit@2.9.0",
            "xunit.runner.visualstudio@2.8.2",
        ],
        "environment_variables": ["PORT"],
        "docker_support": True,
        "total_loc": total_loc,
        "notes": "Deterministic experience shell slice with stable splash, menu, and MDI endpoints.",
    }
