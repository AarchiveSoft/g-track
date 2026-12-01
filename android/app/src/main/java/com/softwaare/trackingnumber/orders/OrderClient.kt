package com.softwaare.trackingnumber.orders

import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.settings.AppSettings
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException

class OrderClient(private val client: OkHttpClient) {

    /**
     * @param location null = the token's own scope; an id = that stock location (personal phones only).
     * @param trackingNumber the scanned number (with [serviceCode] from a DPD label): the server then
     *   marks each order with whether it would get a customer email ([OrderSummary.mail]).
     */
    suspend fun recentOrders(
        settings: AppSettings,
        search: String = "",
        location: String? = null,
        trackingNumber: String? = null,
        serviceCode: String? = null,
    ): OrderResult<OrderPage> {
        // The token decides whose orders the server returns; we only check that it's a scoped one.
        if (!settings.hasOrderScope) return OrderResult.Error(UiText.Res(R.string.orders_no_user))
        val url = baseUrl(settings).newBuilder()
            .addPathSegment("orders")
            .apply { if (search.isNotBlank()) addQueryParameter("q", search) }
            .apply { if (location != null) addQueryParameter("location", location) }
            .apply { if (trackingNumber != null) addQueryParameter("trackingNumber", trackingNumber) }
            .apply { if (serviceCode != null) addQueryParameter("serviceCode", serviceCode) }
            .build()
        return execute(Request.Builder().url(url).get(), settings, OrderJson::parsePage)
    }

    /**
     * @param notify queue the customer email with the tracking link (if the server sends emails).
     * @param serviceCode from the DPD label; lets the server tell DPD Classic from Comfort.
     */
    suspend fun assign(
        settings: AppSettings,
        order: OrderSummary,
        trackingNumber: String,
        notify: Boolean = false,
        serviceCode: String? = null,
    ) = change("assign", settings, order.orderNumber, order.addressId, trackingNumber, notify, serviceCode)

    /** Write again from History after the ERP overwrote it (same data the undo uses). */
    suspend fun reassign(settings: AppSettings, orderNumber: String, addressId: String, trackingNumber: String) =
        change("assign", settings, orderNumber, addressId, trackingNumber)

    /** Are these (order number, tracking number) pairs still in the ERP? */
    suspend fun check(settings: AppSettings, items: List<Pair<String, String>>): OrderResult<List<CheckResult>> {
        val array = JSONArray()
        items.forEach { (order, number) ->
            array.put(JSONObject().put("orderNumber", order).put("trackingNumber", number))
        }
        val body = JSONObject().put("items", array).toString().toRequestBody(JSON)
        val url = baseUrl(settings).newBuilder().addPathSegment("check").build()
        return execute(Request.Builder().url(url).post(body), settings, OrderJson::parseCheck)
    }

    /** Undo: only needs what History stored (order number and customer id), not the whole order. */
    suspend fun unassign(settings: AppSettings, orderNumber: String, addressId: String, trackingNumber: String) =
        change("unassign", settings, orderNumber, addressId, trackingNumber)

    /** Checks the typed order numbers of a Galaxus parcel (all at once, so duplicates and a second
     *  delivery address are found too). */
    suspend fun galaxusCheck(settings: AppSettings, trackingNumber: String, orderNumbers: List<String>) =
        parcel("check", settings, trackingNumber, orderNumbers)

    /** Writes the number into all orders of the parcel; the server checks everything again first. */
    suspend fun galaxusAssign(settings: AppSettings, trackingNumber: String, orderNumbers: List<String>) =
        parcel("assign", settings, trackingNumber, orderNumbers)

    private suspend fun parcel(
        path: String,
        settings: AppSettings,
        trackingNumber: String,
        orderNumbers: List<String>,
    ): OrderResult<ParcelResult> {
        val body = JSONObject()
            .put("trackingNumber", trackingNumber)
            .put("orderNumbers", JSONArray(orderNumbers))
            .toString()
            .toRequestBody(JSON)
        val url = baseUrl(settings).newBuilder().addPathSegment("galaxus").addPathSegment(path).build()
        return execute(Request.Builder().url(url).post(body), settings, OrderJson::parseParcel)
    }

    /** Stops a pending customer email (History). Fails if it was already sent. */
    suspend fun cancelMail(settings: AppSettings, orderNumber: String, trackingNumber: String):
            OrderResult<MailStatus> {
        val body = JSONObject()
            .put("orderNumber", orderNumber)
            .put("trackingNumber", trackingNumber)
            .toString()
            .toRequestBody(JSON)
        val url = baseUrl(settings).newBuilder().addPathSegment("mail").addPathSegment("cancel").build()
        return execute(Request.Builder().url(url).post(body), settings, OrderJson::parseMailCancel)
    }

    private suspend fun change(
        path: String,
        settings: AppSettings,
        orderNumber: String,
        addressId: String,
        trackingNumber: String,
        notify: Boolean = false,
        serviceCode: String? = null,
    ): OrderResult<AssignOutcome> {
        val body = JSONObject()
            .put("orderNumber", orderNumber)
            .put("trackingNumber", trackingNumber)
            .put("addressId", addressId)  // the server checks it matches the order
            .put("notify", notify)
            .apply { if (serviceCode != null) put("serviceCode", serviceCode) }
            .toString()
            .toRequestBody(JSON)
        val url = baseUrl(settings).newBuilder().addPathSegment(path).build()
        return execute(Request.Builder().url(url).post(body), settings, OrderJson::parseOutcome)
    }

    private suspend fun <T> execute(
        builder: Request.Builder,
        settings: AppSettings,
        parse: (String) -> T,
    ): OrderResult<T> = withContext(Dispatchers.IO) {
        val request = builder.header("X-Auth-Token", settings.desktopToken).build()
        try {
            client.newCall(request).execute().use { response ->
                val body = response.body?.string().orEmpty()
                when {
                    response.isSuccessful -> OrderResult.Ok(parse(body))
                    response.code == 401 -> OrderResult.Error(UiText.Res(R.string.orders_token_invalid))
                    else -> OrderResult.Error(
                        UiText.Raw(
                            OrderJson.errorMessage(body) ?: "HTTP ${response.code}"
                        )
                    )
                }
            }
        } catch (e: IOException) {
            OrderResult.Error(UiText.Res(R.string.orders_unreachable))
        } catch (e: JSONException) {
            OrderResult.Error(UiText.Res(R.string.orders_bad_response))
        }
    }

    private fun baseUrl(settings: AppSettings) =
        "http://${settings.desktopHost.trim()}:${settings.desktopPort}/".toHttpUrl()

    private companion object {
        val JSON = "application/json; charset=utf-8".toMediaType()
    }
}