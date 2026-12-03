package io.github.middlewarelab.retrofithttp;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.http.GET;
import retrofit2.http.Streaming;

public interface ShipmentExportClient {
    @Streaming
    @GET("exports/shipments.csv")
    Call<ResponseBody> download();
}
