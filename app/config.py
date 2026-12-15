"""Application settings. Fixed lists + values read from environment variables."""
import os

# Fixed dropdowns instead of free text make matching reliable.
CATEGORIES = ["Electronics", "Wallet & Cards", "Keys", "Bags", "Clothing",
              "Books & Notes", "ID & Documents", "Jewelry & Accessories", "Other"]
LOCATIONS = ["Library", "Cafeteria", "A Block", "B Block", "C Block",
             "Sports Hall", "Dormitory", "Parking Lot", "Main Gate", "Other"]

MATCH_THRESHOLD = 50          # minimum score to suggest a match
VERSION = os.getenv("APP_VERSION", "1.0.0")

# Values that change per environment (set in .env / docker-compose.yml).
STUDENT_INFO = os.getenv("STUDENT_INFO", "Name Surname (ID) & Name Surname (ID)")
DB_PATH = os.getenv("DB_PATH", "data/lostfound.db")
SEED_DEMO = os.getenv("SEED_DEMO", "false").lower() == "true"
