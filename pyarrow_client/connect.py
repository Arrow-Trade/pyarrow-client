from datetime import datetime
import hashlib
import json
import logging
import warnings
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlparse, parse_qs

import pyarrow_client.exceptions as ex
import pyotp

from pyarrow_client.constants import QuoteMode
from pyarrow_client.arrow_utils import expiry_dates
from concurrent.futures import ThreadPoolExecutor, as_completed
from pyarrow_client.arrow_utils import stock_options


from pyarrow_client.__version__ import __version__
from pyarrow_client.constants import Exchange, OrderType, ProductType, Retention, TransactionType, Variety

import dateutil.parser
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import pyarrow_client.constants as constants

log = logging.getLogger(__name__)


class ArrowClient(object):
    DEFAULT_TIMEOUT = 10
    DEFAULT_ROOT_URL = "https://edge.arrow.trade"
    DEFAULT_LOGIN_URL = "https://api.arrow.trade/auth/app/login"
    VALIDATE_2FA_URL = "https://api.arrow.trade/auth/validate-2fa"

    def __init__(
            self, app_id: str,
            timeout: Optional[int] = None,
            debug: bool = False,
            root_url: Optional[str] = None,
            pool_config: Optional[Dict[str, Any]] = None) -> None:
        self.app_id = app_id
        self.timeout = timeout or self.DEFAULT_TIMEOUT
        self.debug = debug
        self.root_url = root_url or self.DEFAULT_ROOT_URL
        self.disable_ssl = False
        self.proxies: Dict[str, str] = {}

        self._token: Optional[str] = None
        self._routes = constants.Routes(root_url=self.root_url)

        pool_config = pool_config or {}
        # Retry only on connection errors (stale keep-alive connections).
        # read=False and raise_on_status=False ensure we never silently retry
        # non-idempotent requests (e.g. place_order) on read/status failures.
        _retry = Retry(
            total=pool_config.get("max_retries", 1),
            connect=pool_config.get("max_retries", 1),
            read=False,
            redirect=3,
            raise_on_status=False,
            backoff_factor=pool_config.get("backoff_factor", 0.2),
        )
        _adapter = HTTPAdapter(
            max_retries=_retry,
            pool_connections=pool_config.get("pool_connections", 2),
            pool_maxsize=pool_config.get("pool_maxsize", 10),
            pool_block=pool_config.get("pool_block", False),
        )
        self.req_session = requests.Session()
        self.req_session.mount("https://", _adapter)
        self.req_session.mount("http://", _adapter)

    def place_order(self,
            exchange: Exchange,
            symbol: str,
            quantity: int,
            disclosed_quantity: int,
            product: ProductType,
            order_type: OrderType,
            variety: Variety,
            transaction_type: TransactionType,
            price: float,
            validity: Retention,
            remarks: Optional[str] = None,
            mpp: bool = False,
            trigger_price: Optional[float] = None) -> str:

        params = self._order_params(exchange, symbol, quantity, product, order_type, transaction_type,
                                    price, validity, disclosed_quantity, remarks, mpp, trigger_price)
        response = self._post(
            self._routes.PLACE_ORDER,
            url_args={"variety": str(variety)},
            params=params
        )
        return response["orderNo"]

    def place_basket_order(self, orders: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Place 1 to 50 regular orders in one call (POST /order/regular/basket).

        Each item takes place_order's keyword arguments (variety excluded):
        exchange, symbol, quantity, product, order_type, transaction_type, price,
        validity, and optionally disclosed_quantity, remarks, mpp, trigger_price.

        Every leg is validated first; if one is invalid nothing is placed and
        ArrowException names its index. Returns {"orderNo": [...], "requestTime"},
        one order number per leg in request order. The exchange can still reject a
        leg on its own, so check each order number in the order book.
        """
        if not 1 <= len(orders) <= 50:
            raise ValueError("place_basket_order takes 1 to 50 orders, got %d" % len(orders))
        params = [self._order_params(**order) for order in orders]
        return self._post(self._routes.BASKET_ORDER, params=params)

    @staticmethod
    def _order_params(exchange: Exchange, symbol: str, quantity: int, product: ProductType,
                      order_type: OrderType, transaction_type: TransactionType, price: float,
                      validity: Retention, disclosed_quantity: int = 0, remarks: Optional[str] = None,
                      mpp: bool = False, trigger_price: Optional[float] = None) -> Dict[str, Any]:
        params = dict(
            exchange=str(exchange),
            symbol=symbol,
            quantity="{qty}".format(qty=quantity),
            disclosedQty="{disclosed_qty}".format(disclosed_qty=disclosed_quantity),
            product=str(product),
            order=str(order_type),
            transactionType=str(transaction_type),
            price="{price}".format(price=price),
            validity=str(validity),
            remarks=remarks or "",
            mpp=mpp,
        )  # type: Dict[str, Any]
        if trigger_price is not None:
            params["triggerPrice"] = "{price}".format(price=trigger_price)
        return params

    def set_token(self, token: str) -> None:
        self._token = token

    def get_token(self) -> str:
        return self._token or ""

    def invalidate_session(self) -> None:
        self._token = None

    # TODO
    def get_instruments(self) -> Any:
        return self._get(self._routes.ALL_INSTRUMENTS)

    # Order Routes
    def get_order_details(self, order_id: str) -> List[Dict[str, Any]]:
        data = self._get(self._routes.GET_ORDER_BY_ID, url_args={"order_id": order_id})
        return self._format_order_response(data)

    def get_order_book(self) -> List[Dict[str, Any]]:
        """Get all user orders."""
        data = self._get(self._routes.GET_USER_ORDERS)
        return self._format_orders_response(data)

    def get_trade_book(self) -> List[Dict[str, Any]]:
        """Get all user trades."""
        data = self._get(self._routes.GET_USER_TRADES)
        return self._format_trades_response(data)


    def get_positions(self) -> List[Dict[str, Any]]:
        """Get all user positions."""
        data = self._get(self._routes.GET_USER_POSITIONS)
        return self._format_orders_response(data)

    def modify_order(
            self,
            order_id: str,
            exchange: Exchange,
            quantity: int,
            symbol: str,
            price: float,
            disclosed_qty: int,
            product: ProductType,
            transaction_type: TransactionType,
            order_type: OrderType,
            validity: Retention,
            remarks: Optional[str] = None,
            mpp: bool = False,
            trigger_price: Optional[float] = None,
    ) -> str:
        """Modify an existing order."""
        params = {
            "exchange": str(exchange),
            "quantity": str(quantity),
            "disclosedQty": str(disclosed_qty),
            "product": str(product),
            "symbol": symbol,
            "transactionType": str(transaction_type),
            "order": str(order_type),
            "price": str(price),
            "validity": str(validity),
            "remarks": remarks or "",
            "mpp": mpp,
        }
        if trigger_price is not None:
            params["triggerPrice"] = str(trigger_price)

        response = self._patch(
            self._routes.UPDATE_ORDER_BY_ID,
            url_args={"order_id": order_id},
            params=params
        )
        return response["message"]

    def cancel_order(self, order_id: str) -> str:
        """Cancel an existing order."""
        response = self._delete(
            self._routes.DELETE_ORDER,
            url_args={"order_id": order_id}
        )
        return response["message"]

    def cancel_all_orders(self):
        data = self._get(self._routes.GET_USER_ORDERS)

        standing_orders = [
            order for order in data
            if order["orderStatus"] in ("OPEN", "TRIGGER_PENDING", "PARTIALLY_FILLED")
        ]
        stuck_pending = [
            order for order in data
            if str(order.get("orderStatus", "")).upper() in ("PENDING", "PENDINGNEW", "PENDING_NEW")
        ]

        results = []
        if standing_orders:
            MAX_WORKERS = 9
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                future_to_order = {
                    executor.submit(self.cancel_order, order["id"]): order["id"]
                    for order in standing_orders
                }

                for future in as_completed(future_to_order):
                    oid = future_to_order[future]
                    try:
                        result = future.result()
                        results.append((oid, "SUCCESS", result))
                    except Exception as e:
                        results.append((oid, "FAILED", str(e)))

        if stuck_pending:
            ids = ", ".join(str(o.get("id", "")) for o in stuck_pending)
            raise ex.GeneralException(
                f"{len(stuck_pending)} order(s) stuck in PENDING "
                f"(exchange connectivity binary is down): {ids}"
            )

        return results

    # User Details Routes
    def get_user_details(self) -> Dict[str, Any]:
        return self._get(self._routes.USER_DETAILS)

    # User Holdings
    def get_holdings(self) -> List[Dict[str, Any]]:
        return self._get(self._routes.GET_USER_HOLDINGS)

    @staticmethod
    def get_expiry_dates(symbol: str, year: Union[str, int]):
        return expiry_dates[symbol][str(year)]

    def get_user_limits(self) -> Dict[str, Any]:
        return self._get(self._routes.GET_USER_LIMITS)

    # Margin Routes
    def order_margin(self,
                     exchange: Exchange,
                     symbol: str,
                     quantity: int,
                     product: ProductType,
                     order_type: OrderType,
                     transaction_type: TransactionType,
                     price: float,
                     include_positions: bool = False) -> Dict[str, Any]:
        params = dict(
            exchange=str(exchange),
            symbol=symbol,
            quantity="{qty}".format(qty=quantity),
            product=str(product),
            order=str(order_type),
            transactionType=str(transaction_type),
            price="{price}".format(price=price),
            includePositions=include_positions
        )  # type: Dict[str, Any]

        return self._post(self._routes.ORDER_MARGIN, params=params)

    def basket_margin(self,
                      orders: List[Dict[str, Any]],
                      include_positions: bool = False) -> Dict[str, Any]:
        params = dict(
            orders=orders,
            includePositions=include_positions
        )  # type: Dict[str, Any]

        return self._post(self._routes.BASKET_MARGIN, params=params)


    # Market Data
    def get_quote(self, mode: QuoteMode, symbol: str, exchange: Exchange):
        data = dict(symbol=symbol, exchange=str(exchange))
        return self._post(self._routes.QUOTE_DATA, url_args=dict(mode=str(mode)),params=data)

    def get_quotes(self, mode: QuoteMode, symbols: list[tuple[str, Exchange]]):
        data = [
            dict(symbol=symbol, exchange=str(exchange))
            for symbol, exchange in symbols
        ]

        return self._post(
            self._routes.QUOTES_DATA,
            url_args=dict(mode=str(mode)),
            params=data  # <-- correct for your wrapper
        )

    # Historical Data
    def historical_data(self,
                        exchange_segment: str,
                        interval: str,
                        from_timestamp: str,
                        to_timestamp: str,
                        symbol: Optional[str] = None,
                        underlying: Optional[str] = None,
                        expiry: Optional[str] = None,
                        option_type: Optional[str] = None,
                        strike: Optional[int] = None,
                        oi: bool = False,
                        fields: Optional[List[str]] = None,
                        ) -> Any:
        """Historical candles via POST https://historical-api.arrow.trade/.

        exchange_segment: NSECM, BSECM, NSEFO, BSEFO or MCXFO.
        Cash: pass symbol (e.g. "SBIN", no series). F&O: underlying, expiry
        ("DD-Mon-YYYY"), option_type ("CE", "PE" or "XX" for futures) and, for
        options, strike in paise. Times are "YYYY-MM-DDTHH:MM:SS" (IST).
        fields applies only to interval="second". Prices come back in paise.
        """
        body: Dict[str, Any] = {
            "exchangeSegment": exchange_segment,
            "interval": interval,
            "from": from_timestamp,
            "to": to_timestamp,
        }
        optional = {"symbol": symbol, "underlying": underlying, "expiry": expiry,
                    "optionType": option_type, "strike": strike, "fields": fields}
        body.update({k: v for k, v in optional.items() if v is not None})
        if oi:
            body["oi"] = True
        return self._post(f"{self._routes.get_candle_url()}/", params=body)

    def historical_contracts(self,
                             exchange_segment: str,
                             from_timestamp: str,
                             to_timestamp: str,
                             underlying: Optional[str] = None,
                             all: bool = False,
                             ) -> Dict[str, Any]:
        """F&O contracts that traded in a date range (at most 1 month), via POST /contracts.

        Returns {underlying: {"YYYY-MM-DD": {"CE": [...], "PE": [...], "FUT": bool}}},
        strikes in paise. Without underlying, all=False returns index underlyings only.
        """
        body: Dict[str, Any] = {"exchangeSegment": exchange_segment,
                                "from": from_timestamp, "to": to_timestamp}
        if underlying:
            body["underlying"] = underlying
        if all:
            body["all"] = True
        return self._post(f"{self._routes.get_candle_url()}/contracts", params=body)

    def candle_data(self,
                    exchange: Exchange,
                    token: str,
                    interval: str,
                    from_timestamp: str,
                    to_timestamp: str,
                    oi: bool = False
                    ) -> Dict[str, Any]:
        """Deprecated: the GET /candle endpoint is retired on 1 January 2027. Use historical_data()."""
        warnings.warn(
            "candle_data() uses the GET /candle endpoint, which is retired on 1 January 2027; "
            "use historical_data() instead",
            DeprecationWarning,
            stacklevel=2,
        )
        # Historical API accepts MCX / NSE / BSE — not MCXFO.
        exchange_path = "MCX" if str(exchange).upper() == "MCXFO" else str(exchange)
        url = f"{self._routes.get_candle_url()}/candle/{exchange_path}/{token}/{interval}"

        params = {
            'from': from_timestamp,
            'to': to_timestamp,
            'oi': int(oi),
        }

        # Pass None for url_args, then params
        return self._get(url, None, params)

    def _authenticate(self, checksum: str, request_token: str) -> Dict[str, str]:
        params = {
            "appID": self.app_id,
            "token": request_token,
            "checkSum": checksum,
            "checksum": checksum,
        }
        response = self._post("https://edge.arrow.trade/auth/app/authenticate-token", params=params)
        if "token" in response:
            self._token = response["token"]
            if self.debug:
                log.debug(f"Token: {self._token}")

        return response

    def login_url(self) -> str:
        return f"{self._routes.get_home_url()}?appID={self.app_id}"

    def login(
            self,
            request_token: str,
            api_secret: Optional[str] = None,
            app_secret: Optional[str] = None) -> Dict[str, str]:
        secret = api_secret or app_secret
        if not secret:
            raise TypeError("login() missing required argument: 'api_secret' (or 'app_secret')")
        checksum = self._generate_checksum(request_token, secret)
        response = self._authenticate(checksum, request_token)
        return response

    def auto_login(
            self,
            user_id: str,
            password: str,
            api_secret: Optional[str] = None,
            totp_secret: Optional[str] = None,
            app_secret: Optional[str] = None) -> Dict[str, str]:
        secret = api_secret or app_secret
        if not secret:
            raise TypeError("auto_login() missing required argument: 'api_secret' (or 'app_secret')")
        if not totp_secret:
            raise TypeError("auto_login() missing required argument: 'totp_secret'")
        login_url = self.DEFAULT_LOGIN_URL
        login_payload = {
            "userID": user_id,
            "password": password,
            "captchaValue": "",
            "captchaID": None,
            "appID": self.app_id,
            "isAppLogin": True
        }

        # Generate the request ID
        try:
            login_resp = self._post(login_url, params=login_payload)
            request_id = login_resp["requestId"]
        except Exception as e:
            log.error("Failed to generate Request id: {}".format(e))
            raise

        # Generate the totp
        try:
            passcode = pyotp.TOTP(totp_secret).now()
        except Exception as e:
            log.error("Failed to Generate TOTP: {}".format(e))
            raise

        # Validate 2FA
        totp_payload = {
            "code": passcode,  # Fixed: use passcode instead of request_id
            "requestId": request_id,
            "userID": user_id,
        }

        try:
            totp_resp = self._post(self.VALIDATE_2FA_URL, params=totp_payload)
            redirect_url = totp_resp["redirectUrl"]
        except Exception as e:
            log.error("Failed to Generate 2FA URL: {}".format(e))
            raise

        try:
            parsed_url = urlparse(redirect_url)
            request_token = parse_qs(parsed_url.query)["request-token"][0]
        except Exception as e:
            log.error("Failed to generate request token: {}".format(e))
            raise

        try:
            response = self.login(request_token=request_token, api_secret=secret)
            self.set_token(response["token"])
            return response
        except Exception as e:
            log.error("Failed to complete login: {}".format(e))
            raise

    def _generate_checksum(self, request_token: str, api_secret: str) -> str:
        input_str = f"{self.app_id}:{api_secret}:{request_token}"
        return hashlib.sha256(input_str.encode("utf-8")).hexdigest()

    # Scheduled Orders
    def place_scheduled_order(self,
            exchange: Exchange,
            symbol: str,
            quantity: int,
            product: ProductType,
            order_type: OrderType,
            transaction_type: TransactionType,
            price: float,
            validity: Retention,
            execution_time: str,
            disclosed_quantity: int = 0,
            remarks: Optional[str] = None,
            trigger_price: Optional[float] = None) -> Dict[str, Any]:
        """Schedule an order to be sent at execution_time (IST, "HH:MM").

        Returns {"orderNo", "triggerAt", "message"}; orderNo identifies the scheduled order.
        """
        params = dict(
            exchange=str(exchange),
            symbol=symbol,
            quantity=str(quantity),
            disclosedQty=str(disclosed_quantity),
            product=str(product),
            order=str(order_type),
            transactionType=str(transaction_type),
            price=str(price),
            validity=str(validity),
            remarks=remarks or "",
            executionTime=execution_time,
        )  # type: Dict[str, Any]
        if trigger_price is not None:
            params["triggerPrice"] = str(trigger_price)
        return self._post(self._routes.SCHEDULED_ORDERS, params=params)

    def get_scheduled_orders(self) -> List[Dict[str, Any]]:
        """List scheduled orders that trigger today or later, in every status."""
        return self._get(self._routes.SCHEDULED_ORDERS)

    def modify_scheduled_order(self,
            order_id: str,
            quantity: int,
            product: ProductType,
            order_type: OrderType,
            price: float,
            validity: Retention,
            execution_time: str,
            trigger_price: Optional[float] = None) -> str:
        """Modify a pending scheduled order. Send the current execution_time to keep it."""
        params = dict(
            quantity=str(quantity),
            product=str(product),
            order=str(order_type),
            price=str(price),
            validity=str(validity),
            executionTime=execution_time,
        )  # type: Dict[str, Any]
        if trigger_price is not None:
            params["triggerPrice"] = str(trigger_price)
        response = self._patch(
            self._routes.SCHEDULED_ORDER_BY_ID,
            url_args={"order_id": order_id},
            params=params
        )
        return response["message"]

    def cancel_scheduled_order(self, order_id: str) -> str:
        """Cancel a pending scheduled order."""
        response = self._delete(
            self._routes.SCHEDULED_ORDER_BY_ID,
            url_args={"order_id": order_id}
        )
        return response["message"]

    def cancel_scheduled_orders(self, order_ids: List[str]) -> Dict[str, str]:
        """Cancel 1 to 50 pending scheduled orders. Returns a status message per order id."""
        response = self._delete(self._routes.SCHEDULED_ORDERS, params={"ids": list(order_ids)})
        return response["statuses"]

    # HTTP Route Methods
    def _get(self, route: str, url_args: Optional[Dict[str, str]] = None, params: Any = None) -> Any:
        return self._request("GET", route, url_args, params)

    def _post(self, route: str, url_args: Optional[Dict[str, str]] = None, params: Any = None,
              query_params: Any = None) -> Any:
        return self._request("POST", route, url_args, params, query_params)

    def _patch(self, route: str, url_args: Optional[Dict[str, str]] = None, params: Any = None,
               query_params: Any = None) -> Any:
        return self._request("PATCH", route, url_args, params, query_params)

    def _delete(self, route: str, url_args: Optional[Dict[str, str]] = None, params: Any = None) -> Any:
        return self._request("DELETE", route, url_args, params)

    def _request(self, method: str, route: str,
                 url_args: Optional[Dict[str, str]] = None,
                 params: Any = None, query_params: Any = None) -> Any:
        # Build URL
        url = route.format(**url_args) if url_args else route

        # Headers
        headers = {
            "User-Agent": f"pyarrow-client/{__version__}",
            "appID": self.app_id,
            "Content-Type": "application/json"  # Add explicit content type
        }

        # Only add token header if we actually have a token (not empty string)
        if self._token:
            headers["token"] = self._token

        if self.debug:
            log.debug(f"Request: {method} {url} params={json.dumps(params)} headers={json.dumps(headers)}")

        # Handle parameters correctly
        json_data = None
        query_params_final = query_params

        if method in ["POST", "PUT", "PATCH", "DELETE"]:
            json_data = params
        elif method == "GET" and params:
            query_params_final = params
        try:
            r = self.req_session.request(
                method=method,
                url=url,
                json=json_data,
                params=query_params_final,
                headers=headers,
                verify=not self.disable_ssl,
                allow_redirects=True,
                timeout=self.timeout,
                proxies=self.proxies
            )
        except Exception as e:
            raise e

        if self.debug:
            log.debug(f"Response: {method} {url}\n{r.content[:1000]!r}")

        # Catch infrastructure-level errors (nginx 502/503/504, load balancer
        # timeouts, etc.) before inspecting content-type. These come back as
        # text/html and would otherwise raise a confusing DataException.
        # Headers are always logged at WARNING so the caller can identify which
        # layer (CDN, WAF, ALB, nginx) generated the error — if not in nginx
        # logs it means the response came from a proxy sitting in front of it.
        if r.status_code >= 500:
            log.warning(
                f"HTTP {r.status_code} {method} {url} — response headers: {dict(r.headers)}"
            )
            raise ex.GeneralException(
                f"HTTP {r.status_code} from server: {r.content[:200]!r}",
                code=r.status_code,
            )

        content_type = r.headers.get("content-type", "")

        # JSON response
        if "json" in content_type:
            try:
                data = r.json()
            except ValueError:
                raise ex.DataException(f"Invalid JSON response: {r.content!r}", method=method, url=url)

            if isinstance(data, dict):
                # 404/405 bodies are just {"message": ...}, so the HTTP status decides too.
                if r.status_code >= 400 or data.get(constants.STATUS) in (constants.ERROR, "failure") or data.get(constants.ERROR_CODE):
                    if r.status_code == 403:
                        # TODO: handle session expiry
                        pass
                    exp = getattr(ex, str(data.get(constants.ERROR_CODE)), ex.GeneralException)
                    # historical-api.arrow.trade sends "errorMessage" instead of "message".
                    message = data.get(constants.ERROR_MESSAGE) or data.get("errorMessage") or "Unknown Error"
                    raise exp(message, code=r.status_code, method=method, url=url)
                return data.get("data", data)
            return data

        # Binary response
        if "octet-stream" in content_type:
            return r.content

        # Unknown response type
        raise ex.DataException(f"Unknown Content-Type ({content_type}) Response: {r.content[:1000]!r}", method=method, url=url)

    # Data Parsing Methods
    def _format_order_response(self, data: Union[Dict[str, Any], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        """Format order response data."""
        order_list = [data] if isinstance(data, dict) else data
        return self._format_datetime_fields(order_list, ["timeStamp", "exchangeUpdateTime", "requestTime"])

    def _format_orders_response(self, data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Format orders response data."""
        return self._format_datetime_fields(data, ["timeStamp", "exchangeUpdateTime"])

    def _format_trades_response(self, data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Format trades response data."""
        return self._format_datetime_fields(data, ["fillTime", "timeStamp", "exchangeUpdateTime", "requestTime"])

    @staticmethod
    def _format_datetime_fields(data: List[Dict[str, Any]], datetime_fields: List[str]) -> List[Dict[str, Any]]:
        """Convert datetime strings and epoch times in response data."""
        for item in data:
            # Convert datetime strings
            for field in datetime_fields:
                if item.get(field) and len(str(item[field])) == 19:
                    item[field] = dateutil.parser.parse(item[field])

            # Convert epoch time to int
            if item.get("orderTime"):
                dt = datetime.strptime(item["orderTime"], "%Y-%m-%dT%H:%M:%S")
                item["orderTime"] = int(dt.timestamp())

        return data

    def get_holidays(self) -> Dict[str, Any]:
        return self._get(self._routes.HOLIDAYS_LIST)

    def get_index_list(self) -> List[Dict[str, Any]]:
        return self._get(self._routes.INDEX_LIST)

    def get_option_chain_symbols(self):
        return self._get(self._routes.OPTION_CHAIN_SYMBOLS)

    def get_option_chain(self, underlying: str, exchange: Exchange, count: int, expiry: str,
                         depth: int = 0, greeks: bool = False) -> Any:
        """Fetch the option chain.

        depth=1 adds the best bid and ask to every option; greeks=True adds IV and Greeks.
        """
        params = dict(
            underlying=str(underlying),
            exchange=str(exchange),
            count=str(count),
            expiry=expiry
        )  # type: Dict[str, Any]
        if depth:
            params["depth"] = str(depth)
        if greeks:
            params["greeks"] = True
        return self._post(self._routes.OPTION_CHAIN, params=params)

    def get_greeks(self, instruments: list[tuple[str, Exchange]]) -> Any:
        """Fetch option Greeks for one or more instruments.

        POST /info/greeks with a JSON array of {exchange, symbol}.
        """
        data = [
            dict(symbol=symbol, exchange=str(exchange))
            for symbol, exchange in instruments
        ]
        return self._post(self._routes.GREEKS, params=data)

    # Utility by Arrow

    def get_stock_option_symbols(self):
        return stock_options["symbols"]

    # Properties
    @property
    def token(self) -> str:
        return self._token or ""


Arrow = ArrowClient