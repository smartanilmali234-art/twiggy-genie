"""Typed MCP tool outputs: every tool returns {ok, result} or {ok, error}."""
from typing_extensions import NotRequired, TypedDict

class Restaurant(TypedDict):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    lat: float
    lng: float
    open_hours: str
    is_open: bool
    eta_minutes: int
    from_price: int

class Dish(TypedDict):
    id: str
    restaurant_id: str
    restaurant: str
    name: str
    cuisine: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    rating: float
    eta_minutes: int

class Item(TypedDict):
    dish_id: str
    name: str
    quantity: int
    price: int
    allergens: list[str]

class Cart(TypedDict):
    items: list[Item]
    total: int

class Quote(Cart):
    confirmation_id: str
    confirmation_code: str
    expires_in_seconds: int
    subtotal: int
    coupon: str
    discount: int
    eta_minutes: int
    over_budget: bool
    needs_large_order_confirmation: bool
    address_assumed: bool
    next_step: str

class Order(TypedDict):
    order_id: str
    status: str
    items: list[Item]
    total: int
    eta_minutes: int
    address: str
    payment: str
    discount: int
    restaurant_id: str

class Profile(TypedDict):
    diet: str
    city: str
    allergens: list[str]
    budget: int | None
    lat: float
    lng: float
    address_assumed: bool

def reply(name, kind):
    return TypedDict(name, {"ok": bool, "result": NotRequired[kind], "error": NotRequired[str]})

ProfileReply = reply("ProfileReply", Profile)
RestaurantsReply = reply("RestaurantsReply", list[Restaurant])
DishesReply = reply("DishesReply", list[Dish])
CartReply = reply("CartReply", Cart)
QuoteReply = reply("QuoteReply", Quote)
OrderReply = reply("OrderReply", Order)
