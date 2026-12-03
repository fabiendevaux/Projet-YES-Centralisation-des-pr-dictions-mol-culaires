"""Exceptions de la pipeline.

Chaque erreur porte un message actionnable : ce qui manque et comment le
reparer. L'interface graphique et la CLI affichent ce message tel quel.
"""


class PipelineError(Exception):
    """Erreur metier de la pipeline (message destine a l'utilisateur)."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        if self.hint:
            return f"{self.message}\n  -> {self.hint}"
        return self.message


class ConfigError(PipelineError):
    """Configuration absente ou incoherente."""


class EnvironmentMissing(PipelineError):
    """Un environnement Python dedie n'est pas installe ou introuvable."""


class ToolMissing(PipelineError):
    """Un executable externe (obabel, ...) est introuvable."""


class LicenseMissing(PipelineError):
    """La licence AgeXtend n'est pas disponible."""


class StepFailed(PipelineError):
    """Une etape a echoue ; le log du sous-processus est joint."""

    def __init__(self, message: str, hint: str = "", log_tail: str = "") -> None:
        super().__init__(message, hint)
        self.log_tail = log_tail

    def __str__(self) -> str:
        base = super().__str__()
        if self.log_tail:
            return f"{base}\n--- fin du journal ---\n{self.log_tail}"
        return base
