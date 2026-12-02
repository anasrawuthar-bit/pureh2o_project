package com.corezyn.pureh2o.admin

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment

class AdminDashboardFragment : Fragment() {

    private lateinit var totalJobsText: TextView
    private lateinit var pendingJobsText: TextView
    private lateinit var revenueText: TextView
    private lateinit var pendingRevenueText: TextView

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View? {
        val view = inflater.inflate(R.layout.fragment_admin_dashboard, container, false)

        totalJobsText = view.findViewById(R.id.totalJobsCount)
        pendingJobsText = view.findViewById(R.id.pendingJobsCount)
        revenueText = view.findViewById(R.id.revenueAmount)
        pendingRevenueText = view.findViewById(R.id.pendingRevenueAmount)

        val refreshBtn = view.findViewById<Button>(R.id.dashboardRefreshBtn)
        val logoutBtn = view.findViewById<Button>(R.id.adminLogoutBtn)

        refreshBtn.setOnClickListener { loadDashboardData() }

        logoutBtn.setOnClickListener {
            AdminApiClient.setToken(requireContext(), null)
            android.webkit.CookieManager.getInstance().removeAllCookies(null)
            Toast.makeText(requireContext(), "Logged out", Toast.LENGTH_SHORT).show()
            (activity as? AdminMainActivity)?.showLogin()
        }

        return view
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        loadDashboardData()
    }

    private fun loadDashboardData() {
        AdminApiClient.cachedServices()?.let(::renderDashboard)
        AdminApiClient.fetchServices { success, error, services ->
            if (view == null) return@fetchServices
            if (success) {
                renderDashboard(services)
            } else if (!error.isNullOrBlank()) {
                Toast.makeText(requireContext(), error, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun renderDashboard(services: List<ServiceJobModel>) {
        totalJobsText.text = services.size.toString()
        pendingJobsText.text = services.count { it.status == "pending" || it.status == "in_progress" }.toString()
        val collected = services.filter { it.paymentStatus == "paid" }.sumOf { it.amount }
        val due = services.filter { it.paymentStatus == "pending" }.sumOf { it.amount }
        revenueText.text = "₹${collected.toInt()}"
        pendingRevenueText.text = "₹${due.toInt()}"
    }
}
