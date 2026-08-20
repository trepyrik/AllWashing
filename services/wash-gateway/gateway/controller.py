from dataclasses import dataclass


@dataclass(frozen=True)
class StartCommand:
    command_id: str
    station_id: str
    credit_minor: int
    idempotency_key: str


class DemoController:
    def start(self, command: StartCommand) -> None:
        if command.credit_minor <= 0:
            raise ValueError("credit must be positive")
        print(
            f"[DEMO CONTROLLER] station={command.station_id} "
            f"credit_minor={command.credit_minor}"
        )
