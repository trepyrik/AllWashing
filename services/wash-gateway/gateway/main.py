import uvicorn

from gateway.api import GatewaySettings, create_app

settings = GatewaySettings.from_env()
app = create_app(settings)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8100, log_level="info")
