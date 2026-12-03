"""Run a shipment quote Wasm module with request-local fuel budgets."""

from importlib.metadata import version
from pathlib import Path

from wasmtime import Config, Engine, Instance, Module, Store, Trap, TrapCode


def quote(engine, module, parcels, fuel):
    store = Store(engine)
    store.set_fuel(fuel)
    instance = Instance(store, module, [])
    calculate = instance.exports(store)["quote_cents"]
    return calculate(store, parcels), store.get_fuel()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def verify():
    config = Config()
    config.consume_fuel = True
    engine = Engine(config)
    module = Module.from_file(engine, Path(__file__).with_name("quote.wat"))
    require(not module.imports, "The quote module should have no host imports")

    budget = 500
    small = quote(engine, module, parcels=3, fuel=budget)
    require(small[0] == 605 and 0 < small[1] < budget, f"Unexpected small quote: {small}")

    try:
        quote(engine, module, parcels=1000, fuel=budget)
    except Trap as error:
        require(error.trap_code == TrapCode.OUT_OF_FUEL, f"Expected fuel exhaustion, got {error.trap_code}")
    else:
        raise AssertionError("The large quote should have exhausted the same budget")

    next_small = quote(engine, module, parcels=3, fuel=budget)
    require(next_small == small, f"A fresh store should give the same result: {next_small}")

    larger = quote(engine, module, parcels=1000, fuel=100_000)
    require(larger[0] == 35_500 and 0 < larger[1] < 100_000, f"Unexpected large quote: {larger}")

    print(f"Wasmtime Python {version('wasmtime')}")
    print(f"3 parcels, fuel=500: fee={small[0]} cents, fuel remaining={small[1]}")
    print("1000 parcels, fuel=500: OUT_OF_FUEL")
    print(f"Fresh store: fee={next_small[0]} cents, fuel remaining={next_small[1]}")
    print(f"1000 parcels, fuel=100000: fee={larger[0]} cents, fuel remaining={larger[1]}")


if __name__ == "__main__":
    verify()
