import pytest
import responses
import urllib.parse
import json
from pyarrow_client.exceptions import ArrowException
from pyarrow_client.connect import ArrowClient
from pyarrow_client.constants import Exchange, QuoteMode

@pytest.fixture
def arrow_client():
    client = ArrowClient(app_id="test_app_id")
    client.set_token("test_token")
    return client

@responses.activate
def test_get_instruments(arrow_client):
    url = f"{arrow_client.root_url}/all"
    mock_response = {
        "status": "success",
        "data": [{"instrument_token": 12345, "tradingsymbol": "RELIANCE"}]
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    data = arrow_client.get_instruments()
    assert len(data) == 1
    assert data[0]["instrument_token"] == 12345

@responses.activate
def test_get_quote(arrow_client):
    url = f"{arrow_client.root_url}/info/quote/{QuoteMode.LTP.value}"
    mock_response = {
        "status": "success",
        "data": {"price": 2500.5}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)
    
    data = arrow_client.get_quote(QuoteMode.LTP, "RELIANCE-EQ", Exchange.NSE)
    assert data["price"] == 2500.5

@responses.activate
def test_get_quotes(arrow_client):
    url = f"{arrow_client.root_url}/info/quotes/{QuoteMode.FULL.value}"
    mock_response = {
        "status": "success",
        "data": [{"symbol": "RELIANCE-EQ", "price": 2500.5}]
    }
    # Using POST method for get_quotes as implemented in connect.py
    responses.add(responses.POST, url, json=mock_response, status=200)
    
    symbols = [("RELIANCE-EQ", Exchange.NSE), ("TCS-EQ", Exchange.NSE)]
    data = arrow_client.get_quotes(QuoteMode.FULL, symbols)
    assert len(data) == 1
    assert data[0]["symbol"] == "RELIANCE-EQ"

@responses.activate
def test_get_quote_mcxfo(arrow_client):
    url = f"{arrow_client.root_url}/info/quote/{QuoteMode.LTP.value}"
    mock_response = {
        "status": "success",
        "data": {"symbol": "GOLDPETAL31JUL26F", "ltp": 14300}
    }
    responses.add(responses.POST, url, json=mock_response, status=200)

    data = arrow_client.get_quote(QuoteMode.LTP, "GOLDPETAL31JUL26F", Exchange.MCXFO)
    assert data["ltp"] == 14300
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert payload["exchange"] == "MCXFO"
    assert payload["symbol"] == "GOLDPETAL31JUL26F"

@responses.activate
def test_get_quotes_mcxfo_batch(arrow_client):
    url = f"{arrow_client.root_url}/info/quotes/{QuoteMode.LTP.value}"
    mock_response = {
        "status": "success",
        "data": [{"symbol": "GOLDPETAL31JUL26F", "ltp": 14300}]
    }
    responses.add(responses.POST, url, json=mock_response, status=200)

    symbols = [
        ("ADANIENT-EQ", Exchange.NSE),
        ("GOLDPETAL31JUL26F", Exchange.MCXFO),
        ("RELIANCE", Exchange.BSE),
    ]
    data = arrow_client.get_quotes(QuoteMode.LTP, symbols)
    assert len(data) == 1
    assert data[0]["symbol"] == "GOLDPETAL31JUL26F"
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert len(payload) == 3
    assert payload[1]["exchange"] == "MCXFO"
    assert payload[1]["symbol"] == "GOLDPETAL31JUL26F"

@responses.activate
def test_candle_data(arrow_client):
    # Notice candle_url is different from root_url
    url = f"{arrow_client._routes.get_candle_url()}/candle/NSE/12345/1?from=2023-01-01&to=2023-01-02&oi=0"
    mock_response = {
        "status": "success",
        "data": [{"t": 1672531200, "o": 2500, "h": 2510, "l": 2490, "c": 2505, "v": 1000}]
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    data = arrow_client.candle_data(
        exchange=Exchange.NSE,
        token="12345",
        interval="1",
        from_timestamp="2023-01-01",
        to_timestamp="2023-01-02"
    )
    assert len(data) == 1
    assert data[0]["c"] == 2505

@responses.activate
def test_candle_data_mcxfo_uses_mcx_path(arrow_client):
    url = f"{arrow_client._routes.get_candle_url()}/candle/MCX/1450056/day?from=2026-08-01T09:00:00&to=2026-08-15T23:30:00&oi=1"
    responses.add(responses.GET, url, json=[[ "2026-08-17T00:00:00+0530", 1, 2, 3, 4, 5 ]], status=200)

    data = arrow_client.candle_data(
        exchange=Exchange.MCXFO,
        token="1450056",
        interval="day",
        from_timestamp="2026-08-01T09:00:00",
        to_timestamp="2026-08-15T23:30:00",
        oi=True,
    )
    assert len(data) == 1

@responses.activate
def test_get_holidays(arrow_client):
    url = f"{arrow_client.root_url}/info/holidays"
    mock_response = {
        "status": "success",
        "data": {"2023-01-26": "Republic Day"}
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    data = arrow_client.get_holidays()
    assert "2023-01-26" in data

@responses.activate
def test_get_index_list(arrow_client):
    url = f"{arrow_client.root_url}/info/index-list"
    mock_response = {
        "status": "success",
        "data": [{"indexName": "NIFTY 50", "token": 256265}]
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    data = arrow_client.get_index_list()
    assert len(data) == 1
    assert data[0]["indexName"] == "NIFTY 50"

@responses.activate
def test_get_option_chain_symbols(arrow_client):
    url = f"{arrow_client.root_url}/info/option-chain-symbols/all"
    mock_response = {
        "status": "success",
        "data": ["NIFTY", "BANKNIFTY"]
    }
    responses.add(responses.GET, url, json=mock_response, status=200)
    
    data = arrow_client.get_option_chain_symbols()
    assert "NIFTY" in data

@responses.activate
def test_get_option_chain(arrow_client):
    url = f"{arrow_client.root_url}/info/option-chain"
    mock_response = {
        "status": "success",
        "data": [{"strikePrice": 18000, "callToken": 123, "putToken": 124}]
    }
    responses.add(responses.POST, url, json=mock_response, status=200)
    
    data = arrow_client.get_option_chain("NIFTY", Exchange.INDEX, 10, "03-APR-2024")
    assert len(data) == 1
    assert data[0]["strikePrice"] == 18000


@responses.activate
def test_get_greeks_posts_exchange_and_symbol(arrow_client):
    url = f"{arrow_client.root_url}/info/greeks"
    mock_response = {
        "status": "success",
        "data": [{
            "iv": 0.16,
            "delta": -0.8,
            "gamma": 0.0004,
            "theta": -48.8,
            "vega": 2.9,
        }]
    }
    responses.add(responses.POST, url, json=mock_response, status=200)

    data = arrow_client.get_greeks([
        ("NIFTY25AUG26C24000", Exchange.NFO),
    ])
    assert data[0]["iv"] == 0.16
    import json
    payload = json.loads(responses.calls[0].request.body)
    assert payload == [{"symbol": "NIFTY25AUG26C24000", "exchange": "NFO"}]

@responses.activate
def test_get_stock_option_symbols(arrow_client):
    # This might use local data instead of an API, but we'll test the output
    data = arrow_client.get_stock_option_symbols()
    assert isinstance(data, list)
    from pyarrow_client.arrow_utils import stock_options
    if "RELIANCE" in stock_options:
         pass # Handled locally without network request

@responses.activate
def test_historical_data_equity(arrow_client):
    url = f"{arrow_client._routes.get_candle_url()}/"
    rows = [["2026-12-10T09:15:00+0530", 113000, 114290, 112740, 114200, 1081900]]
    responses.add(responses.POST, url, json=rows, status=200)

    data = arrow_client.historical_data("NSECM", "5min", "2026-12-10T09:15:00",
                                        "2026-12-10T09:30:00", symbol="SBIN")
    assert data == rows
    sent = json.loads(responses.calls[0].request.body)
    assert sent == {"exchangeSegment": "NSECM", "interval": "5min", "from": "2026-12-10T09:15:00",
                    "to": "2026-12-10T09:30:00", "symbol": "SBIN"}

@responses.activate
def test_historical_data_option_sends_fno_fields(arrow_client):
    responses.add(responses.POST, f"{arrow_client._routes.get_candle_url()}/", json=[], status=200)
    arrow_client.historical_data("NSEFO", "day", "2026-12-09T00:00:00", "2026-12-10T23:59:59",
                                 underlying="NIFTY", expiry="29-Dec-2026", option_type="CE",
                                 strike=2600000, oi=True)
    sent = json.loads(responses.calls[0].request.body)
    assert sent["strike"] == 2600000 and sent["optionType"] == "CE" and sent["oi"] is True
    assert "symbol" not in sent

@responses.activate
def test_historical_data_error_uses_error_message(arrow_client):
    responses.add(responses.POST, f"{arrow_client._routes.get_candle_url()}/",
                  json={"errorMessage": "too much data requested", "status": "error",
                        "errorCode": "BadRequestError"}, status=400)
    with pytest.raises(ArrowException) as exc:
        arrow_client.historical_data("NSECM", "day", "2020-01-01T00:00:00", "2026-12-10T00:00:00",
                                     symbol="SBIN")
    assert exc.value.message == "too much data requested"
    assert exc.value.code == 400

@responses.activate
def test_historical_contracts(arrow_client):
    payload = {"NIFTY": {"2026-12-29": {"CE": [2600000], "PE": [2600000], "FUT": True}}}
    responses.add(responses.POST, f"{arrow_client._routes.get_candle_url()}/contracts",
                  json=payload, status=200)
    data = arrow_client.historical_contracts("NSEFO", "2026-12-01T00:00:00", "2026-12-11T23:59:59",
                                             underlying="NIFTY")
    assert data == payload
    sent = json.loads(responses.calls[0].request.body)
    assert sent == {"exchangeSegment": "NSEFO", "from": "2026-12-01T00:00:00",
                    "to": "2026-12-11T23:59:59", "underlying": "NIFTY"}

def test_candle_data_warns_deprecated(arrow_client):
    with responses.RequestsMock() as rs:
        rs.add(responses.GET, f"{arrow_client._routes.get_candle_url()}/candle/NSE/3045/day", json=[], status=200)
        with pytest.warns(DeprecationWarning):
            arrow_client.candle_data(Exchange.NSE, "3045", "day", "2026-12-09T00:00:00", "2026-12-10T00:00:00")

@responses.activate
def test_get_option_chain_sends_depth_and_greeks_only_when_asked(arrow_client):
    import json
    url = f"{arrow_client.root_url}/info/option-chain"
    responses.add(responses.POST, url, json={"status": "success", "data": []}, status=200)
    responses.add(responses.POST, url, json={"status": "success", "data": []}, status=200)

    arrow_client.get_option_chain("NIFTY", Exchange.INDEX, 10, "21-JUL-2026")
    arrow_client.get_option_chain("NIFTY", Exchange.INDEX, 10, "21-JUL-2026", depth=1, greeks=True)

    plain = json.loads(responses.calls[0].request.body)
    assert "depth" not in plain and "greeks" not in plain
    full = json.loads(responses.calls[1].request.body)
    assert full["depth"] == "1" and full["greeks"] is True
