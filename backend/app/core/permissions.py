"""Role / permission catalog. Seeded into the database by migration and checked server-side."""

FARM_OWNER = "farm_owner"
FARM_MANAGER = "farm_manager"
WORKER = "worker"
VETERINARIAN = "veterinarian"
BUYER = "buyer"
SELLER = "seller"
ADMIN = "admin"

ROLE_CODES = (FARM_OWNER, FARM_MANAGER, WORKER, VETERINARIAN, BUYER, SELLER, ADMIN)
SELF_SERVICE_ROLES = (FARM_OWNER, BUYER, SELLER, VETERINARIAN)  # roles a user may add to themselves
ROLE_NAMES = {
    FARM_OWNER: "Farm Owner",
    FARM_MANAGER: "Farm Manager",
    WORKER: "Worker",
    VETERINARIAN: "Veterinarian",
    BUYER: "Buyer",
    SELLER: "Seller / Supplier",
    ADMIN: "Ovelo Admin",
}

PERMISSIONS = {
    "farm.create": "Create farms",
    "farm.access": "Access farms where the user is a member",
    "health.record": "Write veterinary/professional health records",
    "market.buy": "Place marketplace orders",
    "market.sell": "Create listings and fulfil orders",
    "admin.users": "Manage users and roles",
    "admin.moderate": "Moderate marketplace, reviews and disputes",
    "admin.verify": "Approve or reject verification requests",
    "admin.audit": "Read audit logs",
    "admin.settings": "Manage platform settings",
}

ROLE_PERMISSIONS: dict[str, list[str]] = {
    FARM_OWNER: ["farm.create", "farm.access"],
    FARM_MANAGER: ["farm.access"],
    WORKER: ["farm.access"],
    VETERINARIAN: ["farm.access", "health.record"],
    BUYER: ["market.buy"],
    SELLER: ["market.sell", "market.buy"],
    ADMIN: list(PERMISSIONS.keys()),
}

# Farm-scoped membership roles and their capabilities
MEMBER_OWNER = "owner"
MEMBER_MANAGER = "manager"
MEMBER_WORKER = "worker"
MEMBER_VET = "veterinarian"
MEMBER_ROLES = (MEMBER_OWNER, MEMBER_MANAGER, MEMBER_WORKER, MEMBER_VET)

CAP_READ = "read"
CAP_OPS = "ops"  # record daily operations
CAP_MANAGE = "manage"  # sheds, batches, workers, tasks, inventory, sensors
CAP_FINANCE = "finance"  # read/write finance
CAP_HEALTH = "health"  # professional health records
CAP_OWNER = "owner"  # delete/archive farm, manage members

MEMBER_CAPS: dict[str, set[str]] = {
    MEMBER_OWNER: {CAP_READ, CAP_OPS, CAP_MANAGE, CAP_FINANCE, CAP_HEALTH, CAP_OWNER},
    MEMBER_MANAGER: {CAP_READ, CAP_OPS, CAP_MANAGE},  # + CAP_FINANCE if can_view_finance
    MEMBER_WORKER: {CAP_READ, CAP_OPS},
    MEMBER_VET: {CAP_READ, CAP_HEALTH},
}

VERIFICATION_PURPOSES = ("email_verify", "phone_verify", "password_reset")
