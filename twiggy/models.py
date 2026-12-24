"""Contracts shared by REST, FastMCP and the ordering agent."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CITIES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
ALLERGENS = ("peanut", "tree_nut", "dairy", "gluten", "egg", "shellfish", "soy")
Diet = Literal["veg", "nonveg", "eggetarian", "jain"]
DishId = Annotated[str, Field(pattern=r"^D\d{4}$")]
RestaurantId = Annotated[str, Field(pattern=r"^R\d{3}$")]
Quantity = Annotated[int, Field(ge=1, le=50)]
Money = Annotated[int, Field(ge=1, le=100000)]
Spice = Annotated[int, Field(ge=1, le=5)]
Status = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


def city_name(value: str) -> str:
    value = value.strip().title()
    value = {"Bangalore": "Bengaluru", "New Delhi": "Delhi"}.get(value, value)
    if value not in CITIES:
        raise ValueError("Choose a supported city")
    return value


def normalize_allergens(values: list[str]) -> list[str]:
    aliases = {
        "peanuts": "peanut",
        "tree_nuts": "tree_nut",
        "milk": "dairy",
        "soya": "soy",
        "eggs": "egg",
        "wheat": "gluten",
        "groundnut": "peanut",
    }
    result = set()
    for a in values:
        a = a.lower().strip().replace(" ", "_").replace("-", "_")
        if a in ("nuts", "nut"):
            result.update(("peanut", "tree_nut"))
        else:
            result.add(aliases.get(a, a))
    if result.difference(ALLERGENS):
        raise ValueError("Unsupported allergen. Available labels are " + ", ".join(ALLERGENS))
    return sorted(result)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Input):
    city: str = "Bengaluru"
    address: str = Field(default="", max_length=180)
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: Money = 500
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    _city = field_validator("city")(city_name)
    _allergens = field_validator("allergens")(normalize_allergens)

    @model_validator(mode="after")
    def coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both latitude and longitude")
        if not self.address:
            self.address = self.city + " city centre"
        return self


class Filters(Input):
    query: str = Field(default="", max_length=100)
    cuisine: str = Field(default="", max_length=50)
    city: str | None = None
    veg: bool | None = None
    diet: Diet | None = None
    max_price: Money | None = None
    min_rating: float = Field(default=0, ge=0, le=5)
    max_eta: int | None = Field(default=None, ge=1, le=600)
    min_spice: Spice = 1
    max_spice: Spice = 5
    exclude_allergens: list[str] = Field(default_factory=list)
    open_only: bool = True
    _allergens = field_validator("exclude_allergens")(normalize_allergens)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value):
        return city_name(value) if value is not None else None


class Dish(BaseModel):
    id: DishId
    restaurant_id: RestaurantId
    name: str
    price: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    spice_level: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class Restaurant(BaseModel):
    id: RestaurantId
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    distance_km: float
    travel_minutes: int
    eta_minutes: int
    min_price: int
    matches: list[Dish]


class Search(BaseModel):
    restaurants: list[Restaurant]


class Menu(BaseModel):
    restaurant_id: RestaurantId
    name: str
    is_open: bool
    dishes: list[Dish]


class Line(BaseModel):
    dish: Dish
    quantity: int
    subtotal: int


class Cart(BaseModel):
    restaurant_id: str | None
    restaurant: str | None
    items: list[Line]
    total: int
    budget: int
    eta_minutes: int
    address: str
    city: str


class Preview(Cart):
    confirmation_id: str
    expires_at: int
    requires_second_confirmation: bool
    message: str


class Order(Cart):
    order_id: str
    status: Status
    created_at: int
    can_cancel: bool


class Challenge(BaseModel):
    second_confirmation_id: str
    message: str
    total: int


class Checkout(BaseModel):
    order: Order | None = None
    challenge: Challenge | None = None


class Add(Input):
    dish_id: DishId
    quantity: Quantity = 1
    restaurant_id: RestaurantId | None = None
    replace_dish_id: DishId | None = None
    max_total: Money | None = None


class Edit(Input):
    quantity: int = Field(ge=0, le=50)
    max_total: Money | None = None


class Confirm(Input):
    confirmation_id: str = Field(min_length=1, max_length=128)
    second_confirmation_id: str | None = Field(default=None, max_length=128)
