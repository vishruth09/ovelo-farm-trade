"""Import every model so SQLAlchemy metadata (and Alembic autogenerate) sees all tables."""
from app.models.identity import (  # noqa: F401
    IdempotencyKey, Permission, Role, RolePermission, User, UserRole, UserSession, VerificationToken,
)
from app.models.farm import Batch, Equipment, Farm, FarmMember, FarmMemberShed, FarmSettings, Shed  # noqa: F401
from app.models.company import Company, CompanyRelationship, Contract, Settlement  # noqa: F401
from app.models.operations import (  # noqa: F401
    BirdRecord, CleaningRecord, EnvironmentRecord, FeedRecord, MortalityRecord, WaterRecord, WeightRecord,
)
from app.models.health import HealthRecord, MedicineRecord, VeterinaryRecord  # noqa: F401
from app.models.workforce import (  # noqa: F401
    Attendance, DailyShedEntry, MaintenanceHistory, MaintenanceIssue, Task, TaskAssignment, Worker, WorkerShed,
)
from app.models.inventory_finance import (  # noqa: F401
    Expense, InventoryItem, InventoryTransaction, Revenue, Supplier,
)
from app.models.marketplace import (  # noqa: F401
    BuyerProfile, Dispute, Listing, Order, OrderItem, OrderStatusHistory, PaymentEvent, PaymentReference, Product,
    Review, SellerProfile, Transaction, Verification,
)
from app.models.platform import (  # noqa: F401
    AIEvent, AIInsight, Alert, AuditLog, DeviceStatusEvent, Document, Notification, NotificationDelivery,
    PlatformSetting, Sensor, SensorReading, SyncOperation,
)
from app.models.jobs import JobApplication, JobInvite, JobOpening, WorkerProfile  # noqa: F401
from app.models.vet import VetFarmLink, VetProfile, VetVerificationEvent  # noqa: F401
from app.models.buyer import (  # noqa: F401
    BuyerVerificationEvent, CartItem, DeliveryAddress, ListingView, MarketCategory, SavedListing, SavedSearch,
    SavedSeller,
)
