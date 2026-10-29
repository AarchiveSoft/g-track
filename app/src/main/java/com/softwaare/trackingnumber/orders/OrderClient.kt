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
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException

class OrderClient(private val client: OkHttpClient) {

    /** @param location null = the token's own scope; an id = that stock location (personal phones only). */
    suspend fun recentOrders(settings: AppSettings, search: String = "", location: String? = null):
            OrderResult<OrderPage> {
        // The token decides whose orders the server returns; we only check that it's a scoped one.
        if (!settings.hasOrderScope) return OrderResult.Error(UiText.Res(R.string.orders_no_user))
        val url = baseUrl(settings).newBuilder()
            .addPathSegment("orders")
            .apply { if (search.isNotBlank()) addQueryParameter("q", search) }
            .apply { if (location != null) addQueryParameter("location", location) }
            .build()
        return execute(Request.Builder().url(url).get(), settings, OrderJson::parsePage)
    }

    suspend fun assign(settings: AppSettings, order: OrderSummary, trackingNumber: String) =
        change("assign", settings, order, trackingNumber)

    suspend fun unassign(settings: AppSettings, order: OrderSummary, trackingNumber: String) =
        change("unassign", settings, order, trackingNumber)

    private suspend fun change(
        path: String,
        settings: AppSettings,
        order: OrderSummary,
        trackingNumber: String,
    ): OrderResult<AssignOutcome> {
        val body = JSONObject()
            .put("orderNumber", order.orderNumber)
            .put("trackingNumber", trackingNumber)
            .put("addressId", order.addressId)  // the server checks it matches the order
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