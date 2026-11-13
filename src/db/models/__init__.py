"""Register premium video tables when the models package is imported."""

from src.db.models.premium_video import (  # noqa: F401
    PremiumVideoJob,
    PremiumVideoMessage,
    PresenterProfile,
)
from src.db.models.media_agent import (  # noqa: F401
    MediaAgentMessage,
    MediaAgentWork,
)
