"""Domain exception hierarchy for simulated operational systems."""

from typing import Any


class SimulatedSystemError(Exception):
    """Base domain exception mapped to structured JSON error envelopes."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class DomainValidationError(SimulatedSystemError):
    """Raised when domain inputs violate business validation rules."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "DOMAIN_VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class DomainNotFoundError(SimulatedSystemError):
    """Raised when a referenced store-scoped entity does not exist."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "RESOURCE_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class DomainInvariantError(SimulatedSystemError):
    """Raised when an operation would violate a domain invariant (e.g., negative stock)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVARIANT_VIOLATION",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class InvalidStateTransitionError(SimulatedSystemError):
    """Raised when a lifecycle state transition is not permitted."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_STATE_TRANSITION",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class MCPRegistryError(SimulatedSystemError):
    """Base domain exception for Dynamic MCP Tool Registry operations."""


class MCPValidationError(MCPRegistryError):
    """Raised when MCP inputs, URLs, or schemas fail validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class MCPNotFoundError(MCPRegistryError):
    """Raised when an MCP server or tool is not found or soft-deleted."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_RESOURCE_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class MCPConflictError(MCPRegistryError):
    """Raised on duplicate registration or invalid tool lifecycle state transition."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class MCPForbiddenError(MCPRegistryError):
    """Raised on cross-tenant or unauthorized MCP resource access."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_FORBIDDEN",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class MissingSecretError(MCPRegistryError):
    """Raised when an encrypted credential key or referenced env secret is unavailable."""

    def __init__(
        self,
        message: str = "Configured MCP credential secret or encryption key is unavailable.",
        *,
        code: str = "MCP_SECRET_UNAVAILABLE",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class UnsupportedTransportError(MCPRegistryError):
    """Raised when an unimplemented MCP transport type is requested."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_UNSUPPORTED_TRANSPORT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class MCPConnectionError(MCPRegistryError):
    """Raised on outbound MCP connection, timeout, or protocol failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MCP_CONNECTION_ERROR",
        status_code: int = 502,
        health_status: str = "unreachable",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)
        self.health_status = health_status


class CopilotError(SimulatedSystemError):
    """Base domain exception for Conversational Copilot and H-Approval operations."""


class CopilotNotFoundError(CopilotError):
    """Raised when a conversation, proposal, or approval request is not found in scope."""

    def __init__(
        self,
        message: str = "Copilot resource not found.",
        *,
        code: str = "COPILOT_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class CopilotForbiddenError(CopilotError):
    """Raised on cross-tenant, cross-store, or unauthorized confirmation/approval attempts."""

    def __init__(
        self,
        message: str = "Access to this copilot resource is forbidden.",
        *,
        code: str = "AUTHZ_FORBIDDEN",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class CopilotConflictError(CopilotError):
    """Raised on expired proposals or invalid proposal state transitions."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "COPILOT_PROPOSAL_STATE_CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class HApprovalConflictError(CopilotError):
    """Raised on expired or already-decided HApprovalRequest state transitions."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "H_APPROVAL_STATE_CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class CopilotValidationError(CopilotError):
    """Raised when copilot inputs, tool arguments, or domain constraints fail validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class LLMProviderError(CopilotError):
    """Raised when the configured LLM provider times out, fails, or returns invalid output."""

    def __init__(
        self,
        message: str = "Language model provider is unavailable.",
        *,
        code: str = "COPILOT_LLM_UNAVAILABLE",
        status_code: int = 502,
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


class LLMStructuredValidationError(LLMProviderError):
    """Raised when the LLM responds successfully but output fails schema validation."""

    def __init__(
        self,
        message: str = "Language model returned output that failed schema validation.",
        *,
        code: str = "COPILOT_LLM_INVALID_STRUCTURED_OUTPUT",
        status_code: int = 422,
        validation_summary: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            code=code,
            status_code=status_code,
            details=details,
        )
        self.validation_summary = validation_summary


class MonitoringError(SimulatedSystemError):
    """Base domain exception for Proactive Monitoring operations."""


class MonitoringNotFoundError(MonitoringError):
    """Raised when a monitoring finding, run, or store is not found."""

    def __init__(
        self,
        message: str = "Monitoring resource not found.",
        *,
        code: str = "MONITORING_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class MonitoringForbiddenError(MonitoringError):
    """Raised on cross-tenant, cross-store, or unauthorized monitoring/schedule access."""

    def __init__(
        self,
        message: str = "Access to this monitoring resource is forbidden.",
        *,
        code: str = "AUTHZ_FORBIDDEN",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class MonitoringValidationError(MonitoringError):
    """Raised when monitoring inputs, activity IDs, or policy payloads fail validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MONITORING_VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class MonitoringConflictError(MonitoringError):
    """Raised on invalid finding lifecycle transitions or state conflicts."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MONITORING_STATE_CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class InvalidMonitoringPolicyError(MonitoringError):
    """Raised when a persisted monitoring PolicyRecord fails schema/bounds validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_MONITORING_POLICY",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class AutonomousExecutionError(SimulatedSystemError):
    """Base domain exception for Autonomous Execution operations."""


class AutonomousExecutionNotFoundError(AutonomousExecutionError):
    """Raised when an execution job, state, or store is not found in scope."""

    def __init__(
        self,
        message: str = "Autonomous execution resource not found.",
        *,
        code: str = "EXECUTION_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class AutonomousExecutionForbiddenError(AutonomousExecutionError):
    """Raised on cross-tenant, cross-store, or unauthorized execution/schedule access."""

    def __init__(
        self,
        message: str = "Access to this autonomous execution resource is forbidden.",
        *,
        code: str = "AUTHZ_FORBIDDEN",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class AutonomousExecutionValidationError(AutonomousExecutionError):
    """Raised when execution inputs, activity IDs, or reconciliation payloads fail validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "EXECUTION_VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class AutonomousExecutionConflictError(AutonomousExecutionError):
    """Raised on invalid job lifecycle transitions, pause conflicts, or reconciliation failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "EXECUTION_STATE_CONFLICT",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class InvalidAutonomousPolicyError(AutonomousExecutionError):
    """Raised when a persisted autonomous PolicyRecord fails schema/bounds validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_AUTONOMOUS_POLICY",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class MemoryError(SimulatedSystemError):
    """Base domain exception for Feature 009 Manager & Store Memory operations."""


class MemoryForbiddenError(MemoryError):
    """Raised on unauthorized or cross-tenant/cross-store memory access."""

    def __init__(
        self,
        message: str = "Access to this memory resource is forbidden.",
        *,
        code: str = "MEMORY_FORBIDDEN",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class MemoryNotFoundError(MemoryError):
    """Raised when a store memory or target store is not found within scope."""

    def __init__(
        self,
        message: str = "Store memory record not found.",
        *,
        code: str = "MEMORY_NOT_FOUND",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class MemoryValidationError(MemoryError):
    """Raised when memory input fields fail validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "MEMORY_VALIDATION_ERROR",
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)
