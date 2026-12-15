import pytest
import responses
from pyarrow_client.connect import ArrowClient
from pyarrow_client.exceptions import ArrowException
from pyarrow_client.constants import Exchange, OrderType, ProductType, Retention, TransactionType, Variety

@pytest.fixture
def arrow_client():
    client = ArrowClient(app_id="test_app_id")
    client.set_token("test_token")
    return client

@responses.activate
def test_modify_order(arrow_client):
    url = f"{arrow_client.root_url}/order/regular/12345"
    mock_response = {
        "status": "success",
        "message": "Order modified"
    }
    responses.add(responses.PATCH, url, json=mock_response, status=200)
    
    msg = arrow_client.modify_order(
        order_id="12345",
        exchange=Exchange.NSE,
        quantity=20,
        symbol="RELIANCE-EQ",
        price=105.5,
        disclosed_qty=0,
        product=ProductType.CNC,
        transaction_type=TransactionType.BUY,
        order_type=OrderType.LIMIT,
        validity=Retention.DAY
    )
    assert msg == "Order modified"

@responses.activate
def test_cancel_order(arrow_client):
    url = f"{arrow_client.root_url}/order/regular/12345"
    mock_response = {
        "status": "success",
        "message": "Order cancelled"
    }
    responses.add(responses.DELETE, url, json=mock_response, status=200)
    
    msg = arrow_client.cancel_order("12345")
    assert msg == "Order cancelled"

@responses.activate
def test_cancel_all_orders_errors_on_pending(arrow_client):
    from pyarrow_client.exceptions import GeneralException

    url = f"{arrow_client.root_url}/user/orders"
    responses.add(
        responses.GET,
        url,
        json={
            "status": "success",
            "data": [
                {"id": "open-1", "orderStatus": "OPEN"},
                {"id": "stuck-1", "orderStatus": "PENDING"},
            ],
        },
        status=200,
    )
    responses.add(
        responses.DELETE,
        f"{arrow_client.root_url}/order/regular/open-1",
        json={"status": "success", "message": "cancelled"},
        status=200,
    )

    with pytest.raises(GeneralException, match="PENDING"):
        arrow_client.cancel_all_orders()

@responses.activate
def test_get_order_details(arrow_client):
    url = f"{arrow_client.root_url}/order/12345"
    mock_response = {
        "status": "success",
        "data": [{"orderNo": "12345", "status": "OPEN", "price": 100.0}]
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    details = arrow_client.get_order_details("12345")
    assert len(details) == 1
    assert details[0]["orderNo"] == "12345"
    assert details[0]["status"] == "OPEN"

@responses.activate
def test_order_margin(arrow_client):
    url = f"{arrow_client.root_url}/margin/order"
    mock_response = {
        "status": "success",
        "data": {"marginRequired": 5000.0}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)
    
    margin = arrow_client.order_margin(
        exchange=Exchange.NSE,
        symbol="RELIANCE-EQ",
        quantity=10,
        product=ProductType.CNC,
        order_type=OrderType.MARKET,
        transaction_type=TransactionType.BUY,
        price=0.0
    )
    assert margin["marginRequired"] == 5000.0

@responses.activate
def test_basket_margin(arrow_client):
    url = f"{arrow_client.root_url}/margin/basket"
    mock_response = {
        "status": "success",
        "data": {"marginRequired": 10000.0}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)
    
    orders = [{
        "exchange": Exchange.NSE,
        "symbol": "RELIANCE-EQ",
        "quantity": 10,
        "product": ProductType.CNC,
        "order_type": OrderType.MARKET,
        "transaction_type": TransactionType.BUY,
        "price": 0.0
    }]
    
    margin = arrow_client.basket_margin(orders)
    assert margin["marginRequired"] == 10000.0

@responses.activate
def test_modify_order_mcxfo(arrow_client):
    url = f"{arrow_client.root_url}/order/regular/26072701000257"
    mock_response = {
        "status": "success",
        "message": "Order modified"
    }
    responses.add(responses.PATCH, url, json=mock_response, status=200)

    msg = arrow_client.modify_order(
        order_id="26072701000257",
        exchange=Exchange.MCXFO,
        quantity=1,
        symbol="GOLDPETAL31JUL26F",
        price=14320.0,
        disclosed_qty=0,
        product=ProductType.MIS,
        transaction_type=TransactionType.BUY,
        order_type=OrderType.LIMIT,
        validity=Retention.DAY,
        trigger_price=0.0,
    )
    assert msg == "Order modified"
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert payload["exchange"] == "MCXFO"
    assert payload["price"] == "14320.0"
    assert payload["symbol"] == "GOLDPETAL31JUL26F"

@responses.activate
def test_basket_margin_mcxfo(arrow_client):
    url = f"{arrow_client.root_url}/margin/basket"
    mock_response = {
        "status": "success",
        "data": {"marginRequired": 15000.0}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)

    orders = [{
        "exchange": "MCXFO",
        "quantity": "1",
        "disclosedQty": "0",
        "product": "M",
        "symbol": "GOLDPETAL31JUL26F",
        "transactionType": "B",
        "order": "LMT",
        "price": "14300.0",
        "validity": "DAY",
    }]

    margin = arrow_client.basket_margin(orders, include_positions=False)
    assert margin["marginRequired"] == 15000.0
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert payload["orders"][0]["exchange"] == "MCXFO"
    assert payload["includePositions"] is False

@responses.activate
def test_order_margin_mcxfo(arrow_client):
    url = f"{arrow_client.root_url}/margin/order"
    mock_response = {
        "status": "success",
        "data": {"marginRequired": 12000.0}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)

    margin = arrow_client.order_margin(
        exchange=Exchange.MCXFO,
        symbol="GOLDPETAL31JUL26F",
        quantity=1,
        product=ProductType.NRML,
        order_type=OrderType.LIMIT,
        transaction_type=TransactionType.BUY,
        price=14300.0,
    )
    assert margin["marginRequired"] == 12000.0
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert payload["exchange"] == "MCXFO"


@responses.activate
def test_place_scheduled_order(arrow_client):
    import json
    url = f"{arrow_client.root_url}/order/scheduled"
    responses.add(responses.POST, url, json={
        "status": "success",
        "data": {"orderNo": "SCH1", "triggerAt": "2026-11-30T13:47:00", "message": "order created successfully"},
    }, status=200)

    data = arrow_client.place_scheduled_order(
        exchange=Exchange.NSE, symbol="IDEA-EQ", quantity=1, product=ProductType.CNC,
        order_type=OrderType.MARKET, transaction_type=TransactionType.BUY, price=0,
        validity=Retention.DAY, execution_time="13:47",
    )
    assert data["orderNo"] == "SCH1"
    body = json.loads(responses.calls[0].request.body)
    assert body["executionTime"] == "13:47"
    assert body["order"] == "MKT"
    assert "triggerPrice" not in body


@responses.activate
def test_get_scheduled_orders(arrow_client):
    url = f"{arrow_client.root_url}/order/scheduled"
    responses.add(responses.GET, url, json={"status": "success", "data": [{"id": "SCH1", "orderStatus": "pending"}]}, status=200)
    assert arrow_client.get_scheduled_orders()[0]["orderStatus"] == "pending"


@responses.activate
def test_modify_scheduled_order(arrow_client):
    import json
    url = f"{arrow_client.root_url}/order/scheduled/SCH1"
    responses.add(responses.PATCH, url, json={"status": "success", "data": {"message": "order modified successfully"}}, status=200)

    msg = arrow_client.modify_scheduled_order(
        order_id="SCH1", quantity=2, product=ProductType.CNC, order_type=OrderType.LIMIT,
        price=7.5, validity=Retention.DAY, execution_time="14:00",
    )
    assert msg == "order modified successfully"
    body = json.loads(responses.calls[0].request.body)
    assert body == {"quantity": "2", "product": "C", "order": "LMT", "price": "7.5", "validity": "DAY", "executionTime": "14:00"}


@responses.activate
def test_cancel_scheduled_order(arrow_client):
    url = f"{arrow_client.root_url}/order/scheduled/SCH1"
    responses.add(responses.DELETE, url, json={"status": "success", "data": {"message": "order cancelled successfully"}}, status=200)
    assert arrow_client.cancel_scheduled_order("SCH1") == "order cancelled successfully"


@responses.activate
def test_cancel_scheduled_orders_sends_ids_as_json_body(arrow_client):
    import json
    url = f"{arrow_client.root_url}/order/scheduled"
    statuses = {"SCH1": "order cancelled successfully", "SCH2": "order already in terminal status"}
    responses.add(responses.DELETE, url, json={"status": "success", "data": {"statuses": statuses, "message": "orders cancelled successfully"}}, status=200)

    assert arrow_client.cancel_scheduled_orders(["SCH1", "SCH2"]) == statuses
    request = responses.calls[0].request
    assert json.loads(request.body) == {"ids": ["SCH1", "SCH2"]}
    assert "?" not in request.url


@responses.activate
def test_place_basket_order(arrow_client):
    import json
    url = f"{arrow_client.root_url}/order/regular/basket"
    responses.add(responses.POST, url, json={
        "status": "success",
        "data": {"requestTime": "2026-12-15T10:00:00+05:30", "orderNo": ["26121501000101", "26121501000102"]},
    }, status=200)
    leg = dict(exchange=Exchange.NSE, product=ProductType.MIS, order_type=OrderType.LIMIT,
               transaction_type=TransactionType.BUY, validity=Retention.DAY)
    data = arrow_client.place_basket_order([
        dict(leg, symbol="IDEA-EQ", quantity=2, price=8),
        dict(leg, symbol="AXISBANK-EQ", quantity=1, price=1400),
    ])
    assert data["orderNo"] == ["26121501000101", "26121501000102"]
    body = json.loads(responses.calls[0].request.body)
    assert body == [
        {"exchange": "NSE", "symbol": "IDEA-EQ", "quantity": "2", "disclosedQty": "0", "product": "I",
         "order": "LMT", "transactionType": "B", "price": "8", "validity": "DAY", "remarks": "", "mpp": False},
        {"exchange": "NSE", "symbol": "AXISBANK-EQ", "quantity": "1", "disclosedQty": "0", "product": "I",
         "order": "LMT", "transactionType": "B", "price": "1400", "validity": "DAY", "remarks": "", "mpp": False},
    ]


@responses.activate
def test_place_basket_order_invalid_leg_raises(arrow_client):
    responses.add(responses.POST, f"{arrow_client.root_url}/order/regular/basket",
                  json={"status": "failure", "message": "invalid trading symbol at index 1", "errorCode": 400},
                  status=400)
    leg = dict(exchange=Exchange.NSE, symbol="IDEA-EQ", quantity=1, product=ProductType.MIS,
               order_type=OrderType.LIMIT, transaction_type=TransactionType.BUY, price=1, validity=Retention.DAY)
    with pytest.raises(ArrowException) as exc:
        arrow_client.place_basket_order([leg, dict(leg, symbol="NOPE")])
    assert "index 1" in exc.value.message
    with pytest.raises(ValueError):
        arrow_client.place_basket_order([])
