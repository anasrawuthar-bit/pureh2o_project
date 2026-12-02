package com.corezyn.pureh2o.admin

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment

class AdminServicesFragment : Fragment() {

    private lateinit var servicesContainer: LinearLayout
    private lateinit var progressBar: ProgressBar
    private var currentFilter: String = "pending"
    private var loadGeneration = 0

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View? {
        val view = inflater.inflate(R.layout.fragment_admin_services, container, false)

        servicesContainer = view.findViewById(R.id.servicesListContainer)
        progressBar = view.findViewById(R.id.servicesProgressBar)

        val btnInProgress = view.findViewById<Button>(R.id.filterInProgressBtn)
        val btnPending = view.findViewById<Button>(R.id.filterPendingBtn)
        val btnCompleted = view.findViewById<Button>(R.id.filterCompletedBtn)

        btnInProgress.setOnClickListener { currentFilter = "in_progress"; loadServices() }
        btnPending.setOnClickListener { currentFilter = "pending"; loadServices() }
        btnCompleted.setOnClickListener { currentFilter = "completed"; loadServices() }

        return view
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        loadServices()
    }

    private fun loadServices() {
        view?.findViewById<Button>(R.id.filterPendingBtn)?.isEnabled = currentFilter != "pending"
        view?.findViewById<Button>(R.id.filterInProgressBtn)?.isEnabled = currentFilter != "in_progress"
        view?.findViewById<Button>(R.id.filterCompletedBtn)?.isEnabled = currentFilter != "completed"
        val generation = ++loadGeneration
        val cached = AdminApiClient.cachedServices(currentFilter)
        cached?.let(::renderServices)
        progressBar.visibility = if (cached == null) View.VISIBLE else View.GONE
        AdminApiClient.fetchServices(currentFilter) { success, error, services ->
            if (view == null || generation != loadGeneration) return@fetchServices
            progressBar.visibility = View.GONE
            if (success) {
                if (services != cached) renderServices(services)
            } else {
                val message = error ?: "Failed to load services"
                if (cached != null) {
                    Toast.makeText(requireContext(), message, Toast.LENGTH_SHORT).show()
                } else {
                    servicesContainer.removeAllViews()
                    servicesContainer.addView(TextView(requireContext()).apply { text = message })
                    servicesContainer.addView(Button(requireContext()).apply {
                        text = "Retry"
                        setOnClickListener { loadServices() }
                    })
                }
            }
        }
    }

    private fun renderServices(services: List<ServiceJobModel>) {
        servicesContainer.removeAllViews()
        if (services.isEmpty()) {
            val emptyTv = TextView(requireContext()).apply {
                text = "No service jobs found."
                setPadding(32, 64, 32, 64)
                textAlignment = View.TEXT_ALIGNMENT_CENTER
            }
            servicesContainer.addView(emptyTv)
            return
        }

        for (job in services) {
            val card = layoutInflater.inflate(R.layout.item_service_job, servicesContainer, false)
            card.findViewById<TextView>(R.id.jobTitle).text = "#${job.id} - ${job.serviceTypeDisplay}"
            card.findViewById<TextView>(R.id.jobClient).text = "Client: ${job.clientName}"
            card.findViewById<TextView>(R.id.jobTech).text = "Technician: ${job.technicianName}"
            card.findViewById<TextView>(R.id.jobAmount).text = "Amount: ₹${job.amount} (${job.paymentStatus.uppercase()})"
            card.findViewById<TextView>(R.id.jobStatus).text = job.statusDisplay

            val completeBtn = card.findViewById<Button>(R.id.btnMarkCompleted)
            if (job.status == "completed") {
                completeBtn.visibility = View.GONE
            } else {
                completeBtn.setOnClickListener {
                    val originalLabel = completeBtn.text
                    completeBtn.isEnabled = false
                    completeBtn.text = "Saving…"
                    AdminApiClient.updateServiceJob(
                        serviceId = job.id,
                        status = "completed",
                    ) { updated, error ->
                        if (view == null) return@updateServiceJob
                        completeBtn.isEnabled = true
                        completeBtn.text = originalLabel
                        if (updated) {
                            Toast.makeText(requireContext(), "Job #${job.id} marked as completed!", Toast.LENGTH_SHORT).show()
                            loadServices()
                        } else {
                            Toast.makeText(requireContext(), error ?: "Could not complete job", Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            }

            servicesContainer.addView(card)
        }
    }
}
