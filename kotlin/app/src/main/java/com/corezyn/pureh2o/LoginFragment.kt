package com.corezyn.pureh2o

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.fragment.app.Fragment
import com.corezyn.pureh2o.databinding.FragmentLoginBinding
import java.util.concurrent.Executors

class LoginFragment : Fragment() {
    private var _binding: FragmentLoginBinding? = null
    private val binding get() = _binding!!
    private val executor = Executors.newSingleThreadExecutor()

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentLoginBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        context?.let { ctx ->
            ApiClient.init(ctx)
            val savedUrl = ApiClient.serverUrl().trimEnd('/')
            if (savedUrl.isNotBlank()) {
                binding.etServerUrl.setText(savedUrl)
            }
        }

        binding.changeServer.setOnClickListener {
            binding.etServerUrl.visibility = View.VISIBLE
            binding.etServerUrl.requestFocus()
        }

        binding.btnLogin.setOnClickListener {
            val serverUrl = binding.etServerUrl.text.toString().trim()
            if (serverUrl.isBlank()) {
                binding.tvStatus.text = "Please enter the Server URL."
                return@setOnClickListener
            }
            context?.let { ApiClient.setServerUrl(it, serverUrl) }

            val username = binding.etUsername.text.toString().trim()
            if (username.isBlank()) {
                binding.tvStatus.text = "Please enter your registered mobile number."
                return@setOnClickListener
            }

            performLogin(username, "")
        }

        binding.btnSignup.setOnClickListener {
            val serverUrl = binding.etServerUrl.text.toString().trim()
            if (serverUrl.isNotBlank()) {
                context?.let { ApiClient.setServerUrl(it, serverUrl) }
            }
            (activity as? MainActivity)?.showSignup()
        }
    }

    private fun performLogin(username: String, password: String) {
        binding.progressBar.visibility = View.VISIBLE
        binding.btnLogin.isEnabled = false
        binding.tvStatus.text = "Signing in..."

        executor.execute {
            try {
                val response = ApiClient.login(username, password)
                val token = response.getString("token")
                val userJson = response.getJSONObject("user")
                val user = User.fromJson(userJson)

                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    binding.btnLogin.isEnabled = true
                    
                    context?.let { ctx ->
                        ApiClient.saveSession(ctx, token, user.username, user.role)
                        DeviceRegistrar.registerCurrentDevice(ctx) { message ->
                            activity?.runOnUiThread {
                                Toast.makeText(ctx, message, Toast.LENGTH_SHORT).show()
                            }
                        }
                    }
                    (activity as? MainActivity)?.showDashboard()
                }
            } catch (error: Exception) {
                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    binding.btnLogin.isEnabled = true
                    val msg = error.message.orEmpty().trim()
                    binding.tvStatus.text = if (msg.isNotBlank()) msg else "Sign in failed. Please check your mobile number."
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
